"""METAR station files: parsing on real report lines, request address, coverage.

The report lines below are real observations from the Iowa Environmental
Mesonet archive (public domain), copied from the files under
``data/reference/metar/``. They pin how the archive writes the values the
weather classes depend on: bare and compound thunderstorm tokens, vicinity
thunderstorms, light and moderate snow, freezing rain, an empty weather field,
gusts, and the visibility values at the class boundaries.
"""

from __future__ import annotations

import datetime as dt
import gzip
from pathlib import Path

import pytest

from headwind import config, schemas
from headwind.ingest import manifest, metar

EDDM = """\
EDDM,2019-01-01 18:20,6.21,-DZ,31.00,21.00
EDDM,2019-01-02 07:50,0.93,SHSN,M,16.00
EDDM,2019-01-03 01:20,6.21,,M,9.00
EDDM,2019-01-03 19:20,6.21,-SN,M,11.00
EDDM,2019-01-04 09:20,1.24,SN,M,9.00
EDDM,2019-02-02 02:20,6.21,-FZRA,M,2.00
EDDM,2019-02-02 08:20,2.49,-RA BR,M,2.00
EDDM,2019-02-04 19:50,0.12,FZFG,M,2.00
EDDM,2019-04-27 10:50,6.21,-SHRA VCTS,M,5.00
EDDM,2019-06-10 15:50,6.21,TS,M,6.00
EDDM,2019-06-11 17:20,6.21,+TSRA,M,9.00
EDDM,2019-07-13 13:50,6.21,VCTS,M,12.00
"""
ENGM = """\
ENGM,2019-02-02 18:50,4.97,-FZRA,M,9.00
ENGM,2019-03-17 06:20,0.43,+SN,M,12.00
"""


def _station_file(root: Path, icao: str, body: str) -> manifest.LockEntry:
    path = root / "reference" / "metar" / config.metar_file_name(icao)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress((schemas.METAR.header + "\n" + body).encode()))
    return manifest.describe(
        path,
        data_root=root,
        source=schemas.METAR.name,
        url=metar.request_url(icao),
        hashed=manifest.HASHED_UNCOMPRESSED,
    )


def _convert(root: Path, files: dict[str, str]) -> Path:
    entries = [_station_file(root, icao, body) for icao, body in files.items()]
    output = root / "bronze" / "metar" / "metar.parquet"
    with config.connect() as connection:
        rows = metar.convert(connection, entries, root, output)
    assert rows == sum(body.count("\n") for body in files.values())
    return output


def test_real_report_lines_keep_their_values(tmp_path: Path) -> None:
    output = _convert(tmp_path, {"EDDM": EDDM, "ENGM": ENGM})
    with config.connect() as connection:
        rows = connection.execute(
            f"select * from read_parquet('{output.as_posix()}') order by station, valid"
        ).fetchall()
    assert len(rows) == 14
    by_time = {(row[0], row[1]): row[2:] for row in rows}
    # station, valid -> vsby (miles), wxcodes, gust (kt), sknt (kt)
    assert by_time[("EDDM", dt.datetime(2019, 1, 1, 18, 20))] == (
        6.21,
        "-DZ",
        31.0,
        21.0,
    )
    assert by_time[("EDDM", dt.datetime(2019, 1, 2, 7, 50))] == (
        0.93,
        "SHSN",
        None,
        16.0,
    )
    # An empty weather field and M both mean no code.
    assert by_time[("EDDM", dt.datetime(2019, 1, 3, 1, 20))] == (6.21, None, None, 9.0)
    # Several tokens stay one space-separated string.
    assert by_time[("EDDM", dt.datetime(2019, 2, 2, 8, 20))][1] == "-RA BR"
    assert by_time[("EDDM", dt.datetime(2019, 4, 27, 10, 50))][1] == "-SHRA VCTS"
    # The sign of the intensity survives: light snow and heavy snow differ.
    assert by_time[("EDDM", dt.datetime(2019, 1, 3, 19, 20))][1] == "-SN"
    assert by_time[("ENGM", dt.datetime(2019, 3, 17, 6, 20))][1] == "+SN"


def test_tokens_separate_station_thunderstorms_from_vicinity_ones(
    tmp_path: Path,
) -> None:
    output = _convert(tmp_path, {"EDDM": EDDM, "ENGM": ENGM})
    with config.connect() as connection:
        report = metar.coverage(connection, output)
    tokens = {
        token: (reports, stations) for token, reports, stations in report["tokens"]
    }
    assert tokens["TS"] == (1, 1) and tokens["VCTS"] == (2, 1)
    assert tokens["+TSRA"] == (1, 1)
    assert (
        tokens["-SN"] == (1, 1) and tokens["SN"] == (1, 1) and tokens["+SN"] == (1, 1)
    )
    assert tokens["-FZRA"] == (2, 2)
    assert "" not in tokens and "-RA BR" not in tokens
    # Station, year, hours with a report, hours in the year, reports.
    assert report["station_year"] == [
        ("EDDM", 2019, 12, 8760, 12),
        ("ENGM", 2019, 2, 8760, 2),
    ]
    visibility = {row[0]: row[1:] for row in report["visibility"]}
    # min, max, distinct values, share at the 10 km cap, above the cap, missing
    assert visibility["EDDM"] == (0.12, 6.21, 5, 0.6667, 0, 0.0)
    reports, vsby, wxcodes, gust, sknt, gust_below_wind = report["fields"][0]
    assert (reports, vsby, sknt, gust_below_wind) == (14, 1.0, 1.0, 0)
    assert wxcodes == round(13 / 14, 4) and gust == round(1 / 14, 4)


def test_boundary_visibility_values_convert_to_the_expected_metres() -> None:
    """The archive writes statute miles with two decimals. 0.93 miles is the
    1,500 m boundary and 6.21 miles is the 10 km cap of a METAR."""
    with config.connect() as connection:
        row = connection.execute(
            "select round(0.93 * 1609.344 / 50) * 50, round(6.21 * 1609.344 / 50) * 50, "
            "round(4.97 * 1609.344 / 50) * 50, round(0.5 * 1609.344 / 50) * 50"
        ).fetchone()
    assert row == (1500.0, 10000.0, 8000.0, 800.0)


def test_report_filed_under_another_station_is_refused(tmp_path: Path) -> None:
    with pytest.raises(manifest.IngestError, match="differs from its file: 1 rows"):
        _convert(tmp_path, {"EDDM": EDDM + ENGM.splitlines(keepends=True)[0]})
    assert not (tmp_path / "bronze" / "metar" / "metar.parquet").exists()


def test_report_outside_the_study_years_is_refused(tmp_path: Path) -> None:
    late = "EDDM,2023-01-01 00:20,6.21,M,M,6.00\n"
    with pytest.raises(manifest.IngestError, match="outside 2019 to 2022: 1 rows"):
        _convert(tmp_path, {"EDDM": EDDM + late})
    last = "EDDM,2022-12-31 23:50,6.21,M,M,6.00\n"
    _convert(tmp_path, {"EDDM": EDDM + last})


def test_empty_station_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(manifest.IngestError, match="no report"):
        _convert(tmp_path, {"EDDM": EDDM, "ENGM": ""})


def test_request_address_is_the_registered_one() -> None:
    assert metar.request_url("EGLL") == (
        "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=EGLL"
        "&data=vsby&data=wxcodes&data=gust&data=sknt"
        "&year1=2019&month1=1&day1=1&year2=2023&month2=1&day2=1"
        "&tz=Etc/UTC&format=onlycomma&latlon=no&missing=M&trace=T&direct=no"
        "&report_type=3&report_type=4"
    )
    assert metar.file_station("EGLL_2019_2022.csv.gz") == "EGLL"
    with pytest.raises(manifest.IngestError):
        metar.file_station("EGLL_2019.csv.gz")


def test_stations_are_the_25_airports_of_the_frozen_seed() -> None:
    stations = metar.stations()
    assert len(stations) == 25 and len(set(stations)) == 25
    assert stations[0] == "EDDF" and stations[19] == "LPPT" and stations[-1] == "EFHK"
    planned = metar.planned()
    assert [item.name for item in planned] == [
        config.metar_file_name(icao) for icao in stations
    ]
