"""Tiers, data roots, paths, DuckDB session settings and the only connect call.

Three tiers run the same code on different inputs:

- ``demo``: a seeded synthetic world. Everything lives under ``data/demo/``,
  in the same relative layout as the real data root.
- ``official``: the real EUROCONTROL, METAR and OurAirports files committed
  under ``data/reference/``. No flight rows.
- ``full``: ``official`` plus the OpenSky flight files kept locally in
  ``data/raw/flights/``.

Every path is resolved against ``root()`` at call time, so a copy of the tree
can be driven by setting ``HEADWIND_ROOT``. dbt always runs with the root as its
working directory, which is why the profile and the dbt vars can use the same
relative paths as this module.
"""

from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import duckdb

TIERS: Final[tuple[str, ...]] = ("demo", "official", "full")

# One dict for every DuckDB session. The dbt profile carries the same values
# under one YAML anchor, and a guard test asserts the two are equal.
# TimeZone: flight timestamps are TIMESTAMPTZ, so every date, hour, block, month
# and ISO week derived from them follows the session zone.
DUCKDB_SETTINGS: Final[dict[str, str | int | bool]] = {
    "TimeZone": "UTC",
    "memory_limit": "3GB",
    "threads": 4,
    "temp_directory": "data/tmp",
    "preserve_insertion_order": False,
}

DBT_PROJECT_DIR: Final = "headwind_dbt"

# Study and reserve airports per tier (the demo world is smaller).
N_STUDY: Final[dict[str, int]] = {"demo": 6, "official": 20, "full": 20}
N_RESERVE: Final[dict[str, int]] = {"demo": 2, "official": 5, "full": 5}

STUDY_YEARS: Final[tuple[int, ...]] = (2019, 2020, 2021, 2022)
TRAFFIC_YEARS: Final[tuple[int, ...]] = (2018, 2019, 2020, 2021, 2022)
DELAY_YEARS: Final[tuple[int, ...]] = STUDY_YEARS

OURAIRPORTS_FILE: Final = "airports.csv.gz"
FLIGHTS_FILE_RE: Final = re.compile(r"^flightlist_(\d{8})_(\d{8})\.csv\.gz$")


def root() -> Path:
    """The repository root, or ``HEADWIND_ROOT`` when it is set."""
    override = os.environ.get("HEADWIND_ROOT")
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[2]


def traffic_file_name(year: int) -> str:
    return f"airport_traffic_{year}.csv.gz"


def delay_file_name(year: int) -> str:
    return f"apt_dly_{year}.csv.bz2"


def metar_file_name(icao: str) -> str:
    return f"{icao}_2019_2022.csv.gz"


def flights_file_name(first_day: dt.date, last_day: dt.date) -> str:
    """Name of a monthly flight file, from its first and last calendar day."""
    return f"flightlist_{first_day:%Y%m%d}_{last_day:%Y%m%d}.csv.gz"


@dataclass(frozen=True)
class TierPaths:
    """Every location one tier reads or writes. All paths are absolute."""

    tier: str
    # Inputs and their converted copies: <data_root>/{raw,reference,bronze}.
    data_root: Path
    raw_flights: Path
    reference: Path
    eurocontrol: Path
    metar: Path
    ourairports: Path
    bronze: Path
    manifest: Path
    sources_lock: Path
    # Outputs.
    database: Path
    analysis: Path
    site_data: Path
    run_receipts: Path
    site_receipts: Path
    site_out: Path

    @property
    def bronze_flights(self) -> Path:
        return self.bronze / "flights"

    def bronze_flights_month(self, month: str) -> Path:
        """Bronze file of one month, ``month`` given as ``YYYY-MM``."""
        return self.bronze_flights / f"month={month}" / "flights.parquet"

    @property
    def bronze_airport_traffic(self) -> Path:
        return self.bronze / "eurocontrol" / "airport_traffic.parquet"

    @property
    def bronze_airport_delay(self) -> Path:
        return self.bronze / "eurocontrol" / "airport_delay.parquet"

    @property
    def bronze_metar(self) -> Path:
        return self.bronze / "metar" / "metar.parquet"

    @property
    def bronze_airports(self) -> Path:
        return self.bronze / "ourairports" / "airports.parquet"

    @property
    def run_receipt(self) -> Path:
        """Stage minutes and counts of the latest local run of this tier."""
        return self.run_receipts / "run.json"


def paths(tier: str) -> TierPaths:
    """Resolve the layout of one tier against the current root.

    ============== ======================== ============================ ======================
    field          demo                     official                     full
    ============== ======================== ============================ ======================
    data_root      data/demo                data                         data
    database       data/demo/headwind.duckdb data/official/official.duckdb data/headwind.duckdb
    analysis       data/demo/analysis       data/analysis/official       data/analysis/full
    site_data      data/demo/site_data      data/official/site_data      site/data
    run_receipts   data/demo/receipts       data/receipts/official       data/receipts/full
    site_receipts  data/demo/receipts       data/receipts/official       site/receipts
    site_out       data/demo/site           data/official/site           site/dist
    ============== ======================== ============================ ======================

    Under ``data_root`` every tier has ``raw/flights/``, ``reference/eurocontrol/``,
    ``reference/metar/``, ``reference/ourairports/``, ``bronze/``,
    ``manifest.json`` and ``sources.lock.json``. Only ``site/data`` and
    ``site/receipts`` (full tier) and ``data/reference`` plus
    ``data/sources.lock.json`` are committed.
    """
    base = root()
    data = base / "data"
    if tier == "demo":
        data_root = data / "demo"
        outputs = {
            "database": data_root / "headwind.duckdb",
            "analysis": data_root / "analysis",
            "site_data": data_root / "site_data",
            "run_receipts": data_root / "receipts",
            "site_receipts": data_root / "receipts",
            "site_out": data_root / "site",
        }
    elif tier == "official":
        data_root = data
        outputs = {
            "database": data / "official" / "official.duckdb",
            "analysis": data / "analysis" / "official",
            "site_data": data / "official" / "site_data",
            "run_receipts": data / "receipts" / "official",
            "site_receipts": data / "receipts" / "official",
            "site_out": data / "official" / "site",
        }
    elif tier == "full":
        data_root = data
        outputs = {
            "database": data / "headwind.duckdb",
            "analysis": data / "analysis" / "full",
            "site_data": base / "site" / "data",
            "run_receipts": data / "receipts" / "full",
            "site_receipts": base / "site" / "receipts",
            "site_out": base / "site" / "dist",
        }
    else:
        raise ValueError(f"unknown tier {tier!r}, expected one of {TIERS}")
    reference = data_root / "reference"
    return TierPaths(
        tier=tier,
        data_root=data_root,
        raw_flights=data_root / "raw" / "flights",
        reference=reference,
        eurocontrol=reference / "eurocontrol",
        metar=reference / "metar",
        ourairports=reference / "ourairports",
        bronze=data_root / "bronze",
        manifest=data_root / "manifest.json",
        sources_lock=data_root / "sources.lock.json",
        **outputs,
    )


def mutations_receipt() -> Path:
    """Written by ``headwind mutate`` only."""
    return root() / "site" / "receipts" / "mutations.json"


def dbt_vars(tier: str) -> dict[str, str | int]:
    """The vars passed to dbt for one tier. ``data_root`` is relative to the root."""
    data_root = paths(tier).data_root.relative_to(root()).as_posix()
    return {
        "data_root": data_root,
        "n_study": N_STUDY[tier],
        "n_reserve": N_RESERVE[tier],
    }


def connect(
    tier: str | None = None, read_only: bool = False
) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB session with ``DUCKDB_SETTINGS``. The only connect call.

    With a tier it opens that tier's database file. Without one it opens an
    in-memory database, which is what file conversion and ad hoc reads use.
    """
    settings: dict[str, str | bool | int | float | list[str]] = dict(DUCKDB_SETTINGS)
    temp_directory = root() / str(DUCKDB_SETTINGS["temp_directory"])
    temp_directory.mkdir(parents=True, exist_ok=True)
    settings["temp_directory"] = temp_directory.as_posix()
    if tier is None:
        return duckdb.connect(":memory:", config=settings)
    database = paths(tier).database
    if not read_only:
        database.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(database), read_only=read_only, config=settings)
