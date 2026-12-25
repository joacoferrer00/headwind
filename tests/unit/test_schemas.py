"""The typed source specs: shape, header contract and the reader they build.

Every row below is invented. No source row is used as a fixture.
"""

from __future__ import annotations

import bz2
import datetime as dt
import gzip
from pathlib import Path

import pytest

from headwind import config, schemas


def test_column_counts_match_the_published_files() -> None:
    assert len(schemas.FLIGHTS.columns) == 16
    assert len(schemas.AIRPORT_TRAFFIC.columns) == 13
    assert len(schemas.AIRPORT_DELAY.columns) == 28
    assert schemas.METAR.names == (
        "station",
        "valid",
        "vsby",
        "wxcodes",
        "gust",
        "sknt",
    )
    assert len(schemas.OURAIRPORTS.columns) == 19
    for spec in schemas.SPECS.values():
        assert len(set(spec.names)) == len(spec.names), spec.name


def test_the_two_eurocontrol_families_disagree_on_two_columns() -> None:
    traffic, delay = schemas.AIRPORT_TRAFFIC.types, schemas.AIRPORT_DELAY.types
    assert (traffic["FLT_DATE"], traffic["MONTH_NUM"]) == ("DATE", "VARCHAR")
    assert (delay["FLT_DATE"], delay["MONTH_NUM"]) == ("VARCHAR", "INTEGER")
    assert schemas.AIRPORT_DELAY.names[:8] == (
        *schemas.AIRPORT_TRAFFIC.names[:7],
        "FLT_ARR_1",
    )


def test_bronze_keeps_nine_flight_columns_and_no_spare_identifier() -> None:
    assert len(schemas.FLIGHTS_BRONZE_COLUMNS) == 9
    assert set(schemas.FLIGHTS_BRONZE_COLUMNS) <= set(schemas.FLIGHTS.names)
    dropped = set(schemas.FLIGHTS.names) - set(schemas.FLIGHTS_BRONZE_COLUMNS)
    assert {"registration", "number", "typecode", "latitude_1"} <= dropped


def test_header_contract_accepts_quotes_and_rejects_drift() -> None:
    spec = schemas.OURAIRPORTS
    spec.check_header(",".join(f'"{name}"' for name in spec.names) + "\r\n")
    schemas.FLIGHTS.check_header("\ufeff" + schemas.FLIGHTS.header + "\n")
    with pytest.raises(schemas.SchemaError, match="unexpected"):
        schemas.FLIGHTS.check_header(schemas.FLIGHTS.header + ",extra")
    reordered = ",".join(reversed(schemas.METAR.names))
    with pytest.raises(schemas.SchemaError, match="order differs: True"):
        schemas.METAR.check_header(reordered)
    renamed = schemas.FLIGHTS.header.replace("icao24", "aircraft_uid")
    with pytest.raises(schemas.SchemaError, match="icao24"):
        schemas.FLIGHTS.check_header(renamed)


def test_check_file_reads_plain_gzip_and_bzip2(tmp_path: Path) -> None:
    line = (schemas.AIRPORT_DELAY.header + "\n").encode()
    (tmp_path / "a.csv").write_bytes(line)
    (tmp_path / "a.csv.gz").write_bytes(gzip.compress(line))
    (tmp_path / "a.csv.bz2").write_bytes(bz2.compress(line))
    for name in ("a.csv", "a.csv.gz", "a.csv.bz2"):
        schemas.AIRPORT_DELAY.check_file(tmp_path / name)
    with pytest.raises(schemas.SchemaError, match=r"a\.csv\.gz"):
        schemas.AIRPORT_TRAFFIC.check_file(tmp_path / "a.csv.gz")


def _read(spec: schemas.SourceSpec, path: Path, body: str) -> list[tuple[object, ...]]:
    payload = (spec.header + "\n" + body).encode()
    path.write_bytes(gzip.compress(payload) if path.suffix == ".gz" else payload)
    with config.connect() as connection:
        relation = connection.sql(f"select * from {spec.read_csv_sql(path)}")
        assert tuple(relation.columns) == spec.names
        assert [str(dtype) for dtype in relation.types] == [
            {"TIMESTAMPTZ": "TIMESTAMP WITH TIME ZONE"}.get(dtype, dtype)
            for dtype in spec.types.values()
        ]
        return relation.fetchall()


def test_flight_reader_types_and_empty_fields(tmp_path: Path) -> None:
    body = (
        "ZZZ001,,abc123,,,ZZAA,ZZAB,2020-03-31 22:10:05+00:00,"
        "2020-03-31 23:40:00+00:00,2020-03-31 00:00:00+00:00,1.5,2.5,0.0,3.5,4.5,-12.19\n"
        "ZZZ002,ZZ2,0a1b2c,ZZ-ABC,A320,,,2020-04-01 00:00:01+00:00,"
        "2020-04-01 01:00:00+00:00,2020-04-01 00:00:00+00:00,1.5,2.5,304.8,3.5,4.5,\n"
    )
    rows = _read(schemas.FLIGHTS, tmp_path / "flights.csv.gz", body)
    names = schemas.FLIGHTS.names
    first, second = (dict(zip(names, row, strict=True)) for row in rows)
    # Identifier-like text stays text, an empty field is NULL and never ''.
    assert first["icao24"] == "abc123" and first["number"] is None
    assert second["origin"] is None and second["destination"] is None
    assert second["altitude_2"] is None and first["altitude_2"] == -12.19
    with config.connect() as connection:
        day, hour = connection.execute(
            f"select cast(lastseen as date), hour(lastseen) "
            f"from {schemas.FLIGHTS.read_csv_sql(tmp_path / 'flights.csv.gz')} "
            f"where callsign = 'ZZZ001'"
        ).fetchone()
    assert (day, hour) == (dt.date(2020, 3, 31), 23)


def test_eurocontrol_readers(tmp_path: Path) -> None:
    traffic = _read(
        schemas.AIRPORT_TRAFFIC,
        tmp_path / "traffic.csv.gz",
        "2019,01,JAN,2019-01-01,ZZAA,Alpha,Austria,10,12,22,,,\n",
    )
    assert traffic == [
        (2019, "01", "JAN", dt.date(2019, 1, 1), "ZZAA", "Alpha", "Austria")
        + (10, 12, 22, None, None, None)
    ]
    blank = "," * 19
    delay = _read(
        schemas.AIRPORT_DELAY,
        tmp_path / "delay.csv",
        f"2019,1,JAN,2019-01-01T00:00:00Z,ZZAA,Alpha,Austria,12{blank},v2\n",
    )
    row = dict(zip(schemas.AIRPORT_DELAY.names, delay[0], strict=True))
    assert row["MONTH_NUM"] == 1 and row["FLT_DATE"] == "2019-01-01T00:00:00Z"
    assert row["FLT_ARR_1"] == 12 and row["DLY_APT_ARR_1"] is None
    assert row["DLY_APT_ARR_W_1"] is None and row["ATFM_VERSION"] == "v2"


def test_metar_reader_reads_m_as_null(tmp_path: Path) -> None:
    rows = _read(
        schemas.METAR,
        tmp_path / "ZZAA_2019_2022.csv.gz",
        "ZZAA,2019-01-01 00:20,6.21,M,M,4.00\n"
        "ZZAA,2019-01-01 00:50,0.93,-SN BR,31.00,22.00\n"
        "ZZAA,2019-01-01 01:20,M,M,M,M\n"
        "ZZAA,2019-01-01 01:50,6.21,,M,9.00\n",
    )
    assert rows == [
        ("ZZAA", dt.datetime(2019, 1, 1, 0, 20), 6.21, None, None, 4.0),
        ("ZZAA", dt.datetime(2019, 1, 1, 0, 50), 0.93, "-SN BR", 31.0, 22.0),
        ("ZZAA", dt.datetime(2019, 1, 1, 1, 20), None, None, None, None),
        # An empty present-weather field is the same as M: no code, never ''.
        ("ZZAA", dt.datetime(2019, 1, 1, 1, 50), 6.21, None, None, 9.0),
    ]


def test_ourairports_reader_keeps_quoted_na(tmp_path: Path) -> None:
    body = (
        '1,"ZZAA","large_airport","Alpha, International",48.1,16.5,600,'
        '"NA","NA","NA-XX","Alpha","yes","ZZAA","ZAA",,,,,\n'
    )
    rows = _read(schemas.OURAIRPORTS, tmp_path / "airports.csv.gz", body)
    row = dict(zip(schemas.OURAIRPORTS.names, rows[0], strict=True))
    assert row["name"] == "Alpha, International"
    assert row["continent"] == "NA" and row["iso_country"] == "NA"
    assert row["elevation_ft"] == 600.0 and row["gps_code"] is None
