"""OurAirports ``airports.csv``, pinned to one commit, to bronze Parquet.

The upstream file is rebuilt every night, so the download address carries a
commit hash and two runs read the same bytes. The file gives each airport its
name, IATA code, municipality and elevation.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Final

import duckdb

from headwind import config, schemas
from headwind.ingest import manifest

REPOSITORY: Final = "davidmegginson/ourairports-data"
# Head of the upstream repository on 2026-12-24.
PINNED_COMMIT: Final = "43299cf4f504f743eca25bf0ba21758eea37ff1c"


def url(commit: str = PINNED_COMMIT) -> str:
    return f"https://raw.githubusercontent.com/{REPOSITORY}/{commit}/airports.csv"


def planned() -> list[manifest.Planned]:
    return [
        manifest.Planned(
            name=config.OURAIRPORTS_FILE,
            source=schemas.OURAIRPORTS.name,
            path=f"reference/ourairports/{config.OURAIRPORTS_FILE}",
            url=url(),
            hashed=manifest.HASHED_UNCOMPRESSED,
            commit=PINNED_COMMIT,
        )
    ]


def convert(
    connection: duckdb.DuckDBPyConnection,
    entries: Sequence[manifest.LockEntry],
    data_root: Path,
    output: Path,
) -> int:
    """The airports file into Parquet. Returns the row count."""
    spec = schemas.OURAIRPORTS
    if len(entries) != 1:
        raise manifest.IngestError(
            f"ourairports: expected one file, the lock lists {len(entries)}"
        )
    files = [(entry, data_root / entry.path) for entry in entries]
    manifest.load_csv_files(connection, spec, files, "airports_raw")
    manifest.require_zero(
        connection,
        "select count(*) - count(distinct ident) + count(*) filter (where ident is null) "
        "from airports_raw",
        "ourairports: ident missing or repeated",
    )
    manifest.write_parquet(
        connection, f"select {', '.join(spec.names)} from airports_raw", output
    )
    return manifest.scalar(connection, "select count(*) from airports_raw")
