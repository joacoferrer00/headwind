"""EUROCONTROL airport traffic and airport arrival ATFM delay, to bronze Parquet.

Two yearly file families from the Aviation Intelligence Portal:

- ``airport_traffic_<year>.csv``: daily IFR movements per airport. Stored
  gzip-compressed, decompressing to the published bytes.
- ``apt_dly_<year>.csv.bz2``: daily arrival ATFM delay minutes per airport by
  cause. Stored as downloaded.

Each family becomes one Parquet file with the columns and types of its spec.
Nothing is filtered or renamed here: bronze is the published content, typed.
"""

from __future__ import annotations

import bz2
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

import duckdb

from headwind import config, schemas
from headwind.ingest import manifest

BASE_URL: Final = "https://www.eurocontrol.int/performance/data/download/csv"
_YEAR: Final = re.compile(r"_(\d{4})\.csv")

DELAY_CAUSE_COLUMNS: Final = tuple(
    name
    for name in schemas.AIRPORT_DELAY.names
    if name.startswith("DLY_APT_ARR_") and name != "DLY_APT_ARR_1"
)


def traffic_url(year: int) -> str:
    return f"{BASE_URL}/airport_traffic_{year}.csv"


def delay_url(year: int) -> str:
    return f"{BASE_URL}/apt_dly_{year}.csv.bz2"


def planned() -> list[manifest.Planned]:
    """The nine files of the real data root: traffic 2018 to 2022, delay 2019 to 2022."""
    traffic = [
        manifest.Planned(
            name=config.traffic_file_name(year),
            source=schemas.AIRPORT_TRAFFIC.name,
            path=f"reference/eurocontrol/{config.traffic_file_name(year)}",
            url=traffic_url(year),
            hashed=manifest.HASHED_UNCOMPRESSED,
        )
        for year in config.TRAFFIC_YEARS
    ]
    delay = [
        manifest.Planned(
            name=config.delay_file_name(year),
            source=schemas.AIRPORT_DELAY.name,
            path=f"reference/eurocontrol/{config.delay_file_name(year)}",
            url=delay_url(year),
            hashed=manifest.HASHED_FILE,
        )
        for year in config.DELAY_YEARS
    ]
    return traffic + delay


def file_year(name: str) -> int:
    match = _YEAR.search(name)
    if match is None:
        raise manifest.IngestError(f"{name}: no year in the file name")
    return int(match.group(1))


def _year_case(entries: Sequence[manifest.LockEntry]) -> str:
    cases = " ".join(
        f"when '{entry.name}' then {file_year(entry.name)}" for entry in entries
    )
    return f"case source_file {cases} end"


def convert_traffic(
    connection: duckdb.DuckDBPyConnection,
    entries: Sequence[manifest.LockEntry],
    data_root: Path,
    output: Path,
) -> int:
    """All traffic files into one Parquet file. Returns the row count."""
    spec = schemas.AIRPORT_TRAFFIC
    files = [(entry, data_root / entry.path) for entry in entries]
    manifest.load_csv_files(connection, spec, files, "traffic_raw")
    manifest.require_zero(
        connection,
        "select count(*) from traffic_raw where APT_ICAO is null or FLT_DATE is null "
        f"or YEAR is distinct from {_year_case(entries)} "
        f"or year(FLT_DATE) is distinct from {_year_case(entries)}",
        "airport traffic: airport or date missing, or a date outside its file year",
    )
    manifest.write_parquet(
        connection, f"select {', '.join(spec.names)} from traffic_raw", output
    )
    return manifest.scalar(connection, "select count(*) from traffic_raw")


def convert_delay(
    connection: duckdb.DuckDBPyConnection,
    entries: Sequence[manifest.LockEntry],
    data_root: Path,
    output: Path,
) -> int:
    """All delay files into one Parquet file. Returns the row count.

    DuckDB does not read bzip2, so each file is decompressed with the standard
    library into the temp directory first and removed afterwards.
    """
    spec = schemas.AIRPORT_DELAY
    staging = config.root() / str(config.DUCKDB_SETTINGS["temp_directory"]) / "ingest"
    staging.mkdir(parents=True, exist_ok=True)
    files: list[tuple[manifest.LockEntry, Path]] = []
    try:
        for entry in entries:
            source = data_root / entry.path
            spec.check_file(source)
            plain = staging / entry.name.removesuffix(".bz2")
            with bz2.open(source, "rb") as packed, plain.open("wb") as out:
                shutil.copyfileobj(packed, out, manifest.CHUNK)
            files.append((entry, plain))
        manifest.load_csv_files(connection, spec, files, "delay_raw")
    finally:
        for _, plain in files:
            plain.unlink(missing_ok=True)
    manifest.require_zero(
        connection,
        "select count(*) from delay_raw where APT_ICAO is null "
        "or try_cast(substr(FLT_DATE, 1, 10) as date) is null "
        f"or YEAR is distinct from {_year_case(entries)} "
        "or year(try_cast(substr(FLT_DATE, 1, 10) as date)) is distinct from "
        f"{_year_case(entries)}",
        "airport delay: airport missing, or a date that does not parse or lies "
        "outside its file year",
    )
    manifest.write_parquet(
        connection, f"select {', '.join(spec.names)} from delay_raw", output
    )
    return manifest.scalar(connection, "select count(*) from delay_raw")


def delay_coverage(
    connection: duckdb.DuckDBPyConnection, delay_parquet: Path, airports: Sequence[str]
) -> dict[str, Any]:
    """Row counts and the encoding of empty cells in the delay files.

    Coverage and format only: how many airport-days exist and how empty and
    zero cells are written. No delay minute is read out.
    """
    source = f"read_parquet('{delay_parquet.as_posix()}')"
    listed = ", ".join(f"'{icao}'" for icao in airports) or "''"
    per_airport_year = connection.execute(
        f"select APT_ICAO, YEAR, count(*) from {source} "
        f"where APT_ICAO in ({listed}) group by 1, 2 order by 1, 2"
    ).fetchall()
    per_year = connection.execute(
        f"select YEAR, count(*), count(distinct APT_ICAO), "
        "count(distinct substr(FLT_DATE, 1, 10)) "
        f"from {source} group by 1 order by 1"
    ).fetchall()
    any_cause = " or ".join(f"{name} is not null" for name in DELAY_CAUSE_COLUMNS)
    encoding = connection.execute(
        f"""
        select
            YEAR,
            count(*) as airport_days,
            count(*) filter (where DLY_APT_ARR_1 is null) as total_blank,
            count(*) filter (where DLY_APT_ARR_1 = 0) as total_zero,
            count(*) filter (where DLY_APT_ARR_1 > 0) as total_positive,
            count(*) filter (where DLY_APT_ARR_1 is null and ({any_cause}))
                as blank_total_with_a_cause_value,
            count(*) filter (where DLY_APT_ARR_1 is null and (
                FLT_ARR_1_DLY is not null or FLT_ARR_1_DLY_15 is not null))
                as blank_total_with_a_delayed_count,
            count(*) filter (where DLY_APT_ARR_1 is not null and FLT_ARR_1_DLY is null)
                as value_total_without_delayed_count,
            count(*) filter (where DLY_APT_ARR_1 is null and FLT_ARR_1 > 0)
                as blank_total_with_arrivals,
            count(*) filter (where FLT_ARR_1 is null or FLT_ARR_1 = 0)
                as no_arrivals,
            count(*) filter (where DLY_APT_ARR_1 is not null
                and (FLT_ARR_1 is null or FLT_ARR_1 = 0))
                as value_total_without_arrivals
        from {source}
        group by 1
        order by 1
        """
    )
    names = [column[0] for column in encoding.description]
    return {
        "per_airport_year": per_airport_year,
        "per_year": per_year,
        "encoding": [dict(zip(names, row, strict=True)) for row in encoding.fetchall()],
    }
