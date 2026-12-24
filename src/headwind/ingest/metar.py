"""METAR observations from the Iowa Environmental Mesonet archive, to bronze Parquet.

One request per station covers 2019-01-01 to 2022-12-31 in UTC and returns
visibility (statute miles), present-weather codes, gust and mean wind (knots)
for routine and special reports. The answer is stored gzip-compressed, one file
per station, and all stations become one Parquet file.

Requests are made one after the other, with a pause in between: the archive is
a free public service.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

import duckdb

from headwind import config, schemas
from headwind.ingest import manifest

ENDPOINT: Final = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
# Report types 3 (routine METAR) and 4 (special). The end date is exclusive.
QUERY: Final = (
    "data=vsby&data=wxcodes&data=gust&data=sknt"
    "&year1=2019&month1=1&day1=1&year2=2023&month2=1&day2=1"
    "&tz=Etc/UTC&format=onlycomma&latlon=no&missing=M&trace=T&direct=no"
    "&report_type=3&report_type=4"
)
FIRST_INSTANT: Final = "2019-01-01 00:00:00"
END_INSTANT: Final = "2023-01-01 00:00:00"
# Seconds between two requests to the archive.
PAUSE_SECONDS: Final = 3.0
FILE_SUFFIX: Final = "_2019_2022.csv.gz"
STUDY_AIRPORTS_SEED: Final = "seeds/study_airports.csv"


def request_url(icao: str) -> str:
    return f"{ENDPOINT}?station={icao}&{QUERY}"


def stations() -> list[str]:
    """Study and reserve airports, in the order of the frozen seed."""
    seed = config.root() / config.DBT_PROJECT_DIR / STUDY_AIRPORTS_SEED
    with seed.open(encoding="utf-8", newline="") as handle:
        return [row["icao"] for row in csv.DictReader(handle)]


def planned() -> list[manifest.Planned]:
    """One file per study or reserve airport of the real data root."""
    return [
        manifest.Planned(
            name=config.metar_file_name(icao),
            source=schemas.METAR.name,
            path=f"reference/metar/{config.metar_file_name(icao)}",
            url=request_url(icao),
            hashed=manifest.HASHED_UNCOMPRESSED,
        )
        for icao in stations()
    ]


def file_station(name: str) -> str:
    if not name.endswith(FILE_SUFFIX):
        raise manifest.IngestError(f"{name}: not a station file name")
    return name.removesuffix(FILE_SUFFIX)


def convert(
    connection: duckdb.DuckDBPyConnection,
    entries: Sequence[manifest.LockEntry],
    data_root: Path,
    output: Path,
) -> int:
    """All station files into one Parquet file. Returns the row count.

    ``valid`` stays a naive timestamp: it is UTC because the request asked for
    it, and staging attaches the zone.
    """
    spec = schemas.METAR
    files = [(entry, data_root / entry.path) for entry in entries]
    manifest.load_csv_files(connection, spec, files, "metar_raw")
    station_of = " ".join(
        f"when '{entry.name}' then '{file_station(entry.name)}'" for entry in entries
    )
    manifest.require_zero(
        connection,
        "select count(*) from metar_raw where valid is null "
        f"or valid < timestamp '{FIRST_INSTANT}' or valid >= timestamp '{END_INSTANT}'",
        "metar: report time missing or outside 2019 to 2022",
    )
    manifest.require_zero(
        connection,
        "select count(*) from metar_raw "
        f"where station is distinct from case source_file {station_of} end",
        "metar: station differs from its file",
    )
    for entry in entries:
        if entry.rows == 0:
            raise manifest.IngestError(f"{entry.name}: the station file has no report")
    manifest.write_parquet(
        connection, f"select {', '.join(spec.names)} from metar_raw", output
    )
    return manifest.scalar(connection, "select count(*) from metar_raw")


def coverage(
    connection: duckdb.DuckDBPyConnection, metar_parquet: Path
) -> dict[str, list[tuple[Any, ...]]]:
    """Coverage and format of the station files.

    - ``station_year``: hours holding at least one report, out of the hours of
      the year.
    - ``tokens``: every distinct present-weather token with the number of
      reports and stations it appears in.
    - ``visibility``: per station, the range of the visibility value in statute
      miles, how many distinct values occur, and the share of reports at the
      top value (the 10 km cap of a METAR is 6.21 miles).
    - ``fields``: share of reports with each field present.
    """
    source = f"read_parquet('{metar_parquet.as_posix()}')"
    station_year = connection.execute(
        f"""
        select
            station,
            year(valid) as year,
            count(distinct date_trunc('hour', valid)) as hours_with_report,
            (date_diff('hour', make_timestamp(year(valid), 1, 1, 0, 0, 0),
                make_timestamp(year(valid) + 1, 1, 1, 0, 0, 0))) as hours_in_year,
            count(*) as reports
        from {source}
        group by 1, 2
        order by 1, 2
        """
    ).fetchall()
    tokens = connection.execute(
        f"""
        select token, count(*) as reports, count(distinct station) as stations
        from (
            select station, unnest(string_split(wxcodes, ' ')) as token
            from {source}
            where wxcodes is not null
        )
        group by 1
        order by 2 desc, 1
        """
    ).fetchall()
    visibility = connection.execute(
        f"""
        select
            station,
            min(vsby) as min_miles,
            max(vsby) as max_miles,
            count(distinct vsby) as distinct_values,
            round(avg(case when vsby >= 6.2 then 1.0 else 0.0 end), 4)
                as share_at_6_21_or_more,
            count(*) filter (where vsby > 6.22) as reports_above_6_21,
            round(avg(case when vsby is null then 1.0 else 0.0 end), 4) as share_missing
        from {source}
        group by 1
        order by 1
        """
    ).fetchall()
    fields = connection.execute(
        f"""
        select
            count(*) as reports,
            round(avg((vsby is not null)::int), 4) as vsby_present,
            round(avg((wxcodes is not null)::int), 4) as wxcodes_present,
            round(avg((gust is not null)::int), 4) as gust_present,
            round(avg((sknt is not null)::int), 4) as sknt_present,
            count(*) filter (where gust < sknt) as gust_below_mean_wind
        from {source}
        """
    ).fetchall()
    return {
        "station_year": station_year,
        "tokens": tokens,
        "visibility": visibility,
        "fields": fields,
    }
