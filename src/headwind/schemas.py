"""The single typed spec per source file: column name, order and DuckDB type.

Three consumers read these specs, so the three cannot drift apart:

1. the readers, which build ``read_csv(auto_detect = false, columns = ...)`` from them;
2. the synthetic generator, which writes files with the same header and formats;
3. the header contract, asserted on every real and synthetic file before it is read.

Column names and formats are facts about the published files. No row of any
source lives in this module.
"""

from __future__ import annotations

import bz2
import csv
import gzip
from dataclasses import dataclass
from pathlib import Path
from typing import IO


class SchemaError(ValueError):
    """A file header differs from the spec of its source."""


@dataclass(frozen=True)
class SourceSpec:
    """Ordered, typed columns of one source file family."""

    name: str
    columns: tuple[tuple[str, str], ...]
    # Field values read as NULL. Always passed to the reader explicitly.
    nullstr: tuple[str, ...] = ("",)
    # strptime format of TIMESTAMP columns, when the DuckDB default does not apply.
    timestampformat: str | None = None

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.columns)

    @property
    def types(self) -> dict[str, str]:
        return dict(self.columns)

    @property
    def header(self) -> str:
        """The header line, unquoted, without a line ending."""
        return ",".join(self.names)

    def read_csv_sql(self, path: str | Path) -> str:
        """A DuckDB ``read_csv(...)`` table expression with every type pinned.

        Compression is inferred by DuckDB from the file suffix (``.gz``). Files in
        other containers (``.bz2``) are decompressed by the caller first.
        """
        columns = ", ".join(f"'{name}': '{dtype}'" for name, dtype in self.columns)
        nulls = ", ".join(_sql_string(value) for value in self.nullstr)
        options = [
            _sql_string(Path(path).as_posix()),
            "header = true",
            "auto_detect = false",
            "delim = ','",
            "quote = '\"'",
            "escape = '\"'",
            f"nullstr = [{nulls}]",
            f"columns = {{{columns}}}",
        ]
        if self.timestampformat is not None:
            options.append(f"timestampformat = {_sql_string(self.timestampformat)}")
        return f"read_csv({', '.join(options)})"

    def check_header(self, header_line: str, source: str = "") -> None:
        """Raise SchemaError unless the header holds exactly these columns in order."""
        found = tuple(next(csv.reader([header_line.lstrip("\ufeff").rstrip("\r\n")])))
        if found != self.names:
            missing = [name for name in self.names if name not in found]
            extra = [name for name in found if name not in self.names]
            label = source or self.name
            raise SchemaError(
                f"{label}: header does not match the {self.name} spec "
                f"(expected {len(self.names)} columns, found {len(found)}; "
                f"missing {missing}, unexpected {extra}, "
                f"order differs: {not missing and not extra})"
            )

    def check_file(self, path: str | Path) -> None:
        """Read only the first line of a plain, gzip or bzip2 file and check it."""
        with _open_text(Path(path)) as handle:
            self.check_header(handle.readline(), source=Path(path).name)


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _open_text(path: Path) -> IO[str]:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    if path.suffix == ".bz2":
        return bz2.open(path, "rt", encoding="utf-8", newline="")
    return path.open("rt", encoding="utf-8", newline="")


# OpenSky flight list, Zenodo record 7923702: 48 monthly ``.csv.gz`` files.
# Timestamps are text such as ``2020-03-31 03:29:15+00:00``. ``day`` is midnight
# UTC of the day of last contact. An empty field means missing.
FLIGHTS = SourceSpec(
    name="opensky_flights",
    columns=(
        ("callsign", "VARCHAR"),
        ("number", "VARCHAR"),
        ("icao24", "VARCHAR"),
        ("registration", "VARCHAR"),
        ("typecode", "VARCHAR"),
        ("origin", "VARCHAR"),
        ("destination", "VARCHAR"),
        ("firstseen", "TIMESTAMPTZ"),
        ("lastseen", "TIMESTAMPTZ"),
        ("day", "TIMESTAMPTZ"),
        ("latitude_1", "DOUBLE"),
        ("longitude_1", "DOUBLE"),
        ("altitude_1", "DOUBLE"),
        ("latitude_2", "DOUBLE"),
        ("longitude_2", "DOUBLE"),
        ("altitude_2", "DOUBLE"),
    ),
    nullstr=("",),
)

# The 9 flight columns kept in bronze Parquet. Registration, flight number, type
# code and coordinates are never written to disk after the raw file (ADR 0002).
FLIGHTS_BRONZE_COLUMNS: tuple[str, ...] = (
    "callsign",
    "icao24",
    "origin",
    "destination",
    "firstseen",
    "lastseen",
    "day",
    "altitude_1",
    "altitude_2",
)

# EUROCONTROL "Airport Traffic", one file per year: daily IFR movements per
# airport. ``_1`` columns are Network Manager counts, ``_2`` columns are airport
# operator counts and are blank for many airports. ``FLT_DATE`` is ``2019-01-01``
# and ``MONTH_NUM`` is zero-padded text (``01``).
AIRPORT_TRAFFIC = SourceSpec(
    name="eurocontrol_airport_traffic",
    columns=(
        ("YEAR", "INTEGER"),
        ("MONTH_NUM", "VARCHAR"),
        ("MONTH_MON", "VARCHAR"),
        ("FLT_DATE", "DATE"),
        ("APT_ICAO", "VARCHAR"),
        ("APT_NAME", "VARCHAR"),
        ("STATE_NAME", "VARCHAR"),
        ("FLT_DEP_1", "INTEGER"),
        ("FLT_ARR_1", "INTEGER"),
        ("FLT_TOT_1", "INTEGER"),
        ("FLT_DEP_IFR_2", "INTEGER"),
        ("FLT_ARR_IFR_2", "INTEGER"),
        ("FLT_TOT_IFR_2", "INTEGER"),
    ),
)

# EUROCONTROL "Airport Arrival ATFM Delay", one file per year: daily arrival
# delay minutes per airport, split by cause code. This family disagrees with the
# traffic family on two columns: ``FLT_DATE`` is ``2019-01-01T00:00:00Z`` (the
# date is its first 10 characters) and ``MONTH_NUM`` is an unpadded number (``1``).
# Delay cells are blank on days without regulated arrivals and are read as NULL.
AIRPORT_DELAY = SourceSpec(
    name="eurocontrol_airport_delay",
    columns=(
        ("YEAR", "INTEGER"),
        ("MONTH_NUM", "INTEGER"),
        ("MONTH_MON", "VARCHAR"),
        ("FLT_DATE", "VARCHAR"),
        ("APT_ICAO", "VARCHAR"),
        ("APT_NAME", "VARCHAR"),
        ("STATE_NAME", "VARCHAR"),
        ("FLT_ARR_1", "INTEGER"),
        ("DLY_APT_ARR_1", "INTEGER"),
        ("DLY_APT_ARR_A_1", "INTEGER"),
        ("DLY_APT_ARR_C_1", "INTEGER"),
        ("DLY_APT_ARR_D_1", "INTEGER"),
        ("DLY_APT_ARR_E_1", "INTEGER"),
        ("DLY_APT_ARR_G_1", "INTEGER"),
        ("DLY_APT_ARR_I_1", "INTEGER"),
        ("DLY_APT_ARR_M_1", "INTEGER"),
        ("DLY_APT_ARR_N_1", "INTEGER"),
        ("DLY_APT_ARR_O_1", "INTEGER"),
        ("DLY_APT_ARR_P_1", "INTEGER"),
        ("DLY_APT_ARR_R_1", "INTEGER"),
        ("DLY_APT_ARR_S_1", "INTEGER"),
        ("DLY_APT_ARR_T_1", "INTEGER"),
        ("DLY_APT_ARR_V_1", "INTEGER"),
        ("DLY_APT_ARR_W_1", "INTEGER"),
        ("DLY_APT_ARR_NA_1", "INTEGER"),
        ("FLT_ARR_1_DLY", "INTEGER"),
        ("FLT_ARR_1_DLY_15", "INTEGER"),
        ("ATFM_VERSION", "VARCHAR"),
    ),
)

# METAR observations from the Iowa Environmental Mesonet archive, one file per
# station. ``valid`` is a naive timestamp such as ``2019-01-01 00:20``, in UTC
# because the request sets ``tz=Etc/UTC``. ``vsby`` is statute miles, ``gust``
# and ``sknt`` are knots, ``wxcodes`` holds space-separated present-weather
# tokens. ``M`` marks a missing value in every column. The archive also returns
# an empty ``wxcodes`` field on some reports, which means the same: no code.
METAR = SourceSpec(
    name="iem_metar",
    columns=(
        ("station", "VARCHAR"),
        ("valid", "TIMESTAMP"),
        ("vsby", "DOUBLE"),
        ("wxcodes", "VARCHAR"),
        ("gust", "DOUBLE"),
        ("sknt", "DOUBLE"),
    ),
    nullstr=("M", ""),
    timestampformat="%Y-%m-%d %H:%M",
)

# OurAirports ``airports.csv``, pinned to a commit. The file quotes its text
# fields, so the two-letter codes ``"NA"`` (North America, Namibia) stay text;
# only an empty field is NULL.
OURAIRPORTS = SourceSpec(
    name="ourairports_airports",
    columns=(
        ("id", "BIGINT"),
        ("ident", "VARCHAR"),
        ("type", "VARCHAR"),
        ("name", "VARCHAR"),
        ("latitude_deg", "DOUBLE"),
        ("longitude_deg", "DOUBLE"),
        ("elevation_ft", "DOUBLE"),
        ("continent", "VARCHAR"),
        ("iso_country", "VARCHAR"),
        ("iso_region", "VARCHAR"),
        ("municipality", "VARCHAR"),
        ("scheduled_service", "VARCHAR"),
        ("icao_code", "VARCHAR"),
        ("iata_code", "VARCHAR"),
        ("gps_code", "VARCHAR"),
        ("local_code", "VARCHAR"),
        ("home_link", "VARCHAR"),
        ("wikipedia_link", "VARCHAR"),
        ("keywords", "VARCHAR"),
    ),
)

SPECS: dict[str, SourceSpec] = {
    spec.name: spec
    for spec in (FLIGHTS, AIRPORT_TRAFFIC, AIRPORT_DELAY, METAR, OURAIRPORTS)
}
