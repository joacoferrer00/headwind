"""Source ingestion: fetch, verify, convert to bronze Parquet, manifest.

``run`` is what ``headwind ingest --tier T`` calls. It handles the reference
files first (EUROCONTROL, METAR, OurAirports) and then, on the demo and full
tiers, the flight files.

Reference files, per tier:

- ``official`` and ``full`` read ``data/reference/``. The expected files are
  known in advance (5 traffic years, 4 delay years, one METAR file per study or
  reserve airport, one airports file) and must match ``data/sources.lock.json``
  one to one. A file that is absent is downloaded and checked against its lock
  entry. A file with no lock entry is downloaded once and its checksum is
  written to the lock: that is the first pull.
- ``demo`` reads ``data/demo/reference/``. The generator writes the files and
  the lock, and nothing is ever downloaded.

Every file is hashed and compared with the lock, unless the manifest shows it
was verified before and has not been touched since. ``--verify`` hashes every
file again and prints the coverage report.

Flight files are handled by ``opensky.run``, one month at a time, after the
reference part has passed.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

import duckdb

from headwind import config, schemas
from headwind.ingest import (
    eurocontrol,
    fetch,
    manifest,
    metar,
    opensky,
    ourairports,
)

COVERAGE_FLOOR: Final = 0.90

Converter = Callable[
    [duckdb.DuckDBPyConnection, Sequence[manifest.LockEntry], Path, Path], int
]

# source spec name -> (bronze name, bronze path of a tier, converter)
REFERENCE: Final[
    dict[str, tuple[str, Callable[[config.TierPaths], Path], Converter]]
] = {
    schemas.AIRPORT_TRAFFIC.name: (
        "airport_traffic",
        lambda paths: paths.bronze_airport_traffic,
        eurocontrol.convert_traffic,
    ),
    schemas.AIRPORT_DELAY.name: (
        "airport_delay",
        lambda paths: paths.bronze_airport_delay,
        eurocontrol.convert_delay,
    ),
    schemas.METAR.name: ("metar", lambda paths: paths.bronze_metar, metar.convert),
    schemas.OURAIRPORTS.name: (
        "airports",
        lambda paths: paths.bronze_airports,
        ourairports.convert,
    ),
}


def _say(message: str) -> None:
    print(f"ingest: {message}", flush=True)


def planned_reference() -> list[manifest.Planned]:
    """The reference files of the real data root (35 with 25 airports)."""
    return eurocontrol.planned() + metar.planned() + ourairports.planned()


def _acquire(
    planned: manifest.Planned,
    data_root: Path,
    locked: manifest.LockEntry | None,
) -> manifest.LockEntry:
    """Download one reference file into the data root and describe it.

    With a lock entry the download must match its checksum before it is stored.
    Without one this is the first pull and the checksum found is the one that
    gets recorded.
    """
    spec = schemas.SPECS[planned.source]
    dest = data_root / planned.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    expected = locked.sha256 if locked is not None else None
    if planned.hashed == manifest.HASHED_UNCOMPRESSED:
        fetch.fetch_gzipped(planned.url, dest, sha256=expected, check=spec.check_file)
    else:
        staging = (
            config.root() / str(config.DUCKDB_SETTINGS["temp_directory"]) / "fetch"
        )
        staging.mkdir(parents=True, exist_ok=True)
        staged = staging / planned.name
        try:
            fetch.fetch(planned.url, staged, sha256=expected)
            spec.check_file(staged)
            os.replace(staged, dest)
        finally:
            staged.unlink(missing_ok=True)
    return manifest.describe(
        dest,
        data_root=data_root,
        source=planned.source,
        url=planned.url,
        hashed=planned.hashed,
        commit=planned.commit,
        retrieved=dt.datetime.now(dt.UTC).strftime("%Y-%m-%d"),
    )


def _reference_entries(
    tier: str, paths: config.TierPaths, lock: dict[str, manifest.LockEntry]
) -> tuple[list[manifest.LockEntry], int]:
    """The lock entries of the tier's reference files, downloading what the real
    data root lacks. Returns the entries and the number of downloads."""
    in_lock = [entry for entry in lock.values() if entry.source in REFERENCE]
    if tier == "demo":
        if not in_lock:
            raise manifest.VerificationError(
                f"{paths.sources_lock.name}: no reference file listed for the demo "
                "tier, run `headwind synth` first"
            )
        return in_lock, 0
    wanted = planned_reference()
    names = {planned.name for planned in wanted}
    stale = sorted(entry.name for entry in in_lock if entry.name not in names)
    if stale:
        raise manifest.VerificationError(
            f"{paths.sources_lock.name}: lists reference files nobody expects: {stale}"
        )
    entries: list[manifest.LockEntry] = []
    downloads = 0
    for planned in wanted:
        locked = lock.get(planned.name)
        if locked is not None and (
            locked.url != planned.url or locked.path != planned.path
        ):
            raise manifest.VerificationError(
                f"{planned.name}: the lock and the code disagree on its address or path"
            )
        if locked is None or not (paths.data_root / planned.path).is_file():
            if downloads:
                time.sleep(
                    metar.PAUSE_SECONDS if planned.source == schemas.METAR.name else 1.0
                )
            _say(f"downloading {planned.name}")
            described = _acquire(planned, paths.data_root, locked)
            downloads += 1
            if locked is None:
                # First pull: record it at once, so a killed run keeps its progress.
                lock[planned.name] = locked = described
                manifest.write_lock(paths.sources_lock, lock)
        entries.append(locked)
    return entries, downloads


def _unlisted_files(
    paths: config.TierPaths, entries: Sequence[manifest.LockEntry]
) -> list[str]:
    listed = {(paths.data_root / entry.path).resolve() for entry in entries}
    found = [
        path
        for folder in (paths.eurocontrol, paths.metar, paths.ourairports)
        if folder.is_dir()
        for path in folder.iterdir()
        if path.is_file() and not path.name.endswith((".part", ".tmp"))
    ]
    return sorted(
        path.relative_to(paths.data_root).as_posix()
        for path in found
        if path.resolve() not in listed
    )


def ingest_reference(tier: str, verify: bool) -> int:
    """Verify the reference files of a tier and convert them to bronze."""
    paths = config.paths(tier)
    lock = manifest.read_lock(paths.sources_lock)
    entries, downloads = _reference_entries(tier, paths, lock)
    unlisted = _unlisted_files(paths, entries)
    if unlisted:
        raise manifest.VerificationError(
            f"reference files that are not in {paths.sources_lock.name}: {unlisted}"
        )

    record = manifest.Manifest.load(paths.manifest)
    hashed = accepted = 0
    for entry in entries:
        if not verify and record.accepts(entry, paths.data_root):
            accepted += 1
            continue
        manifest.verify(entry, paths.data_root)
        record.record_file(entry, paths.data_root)
        hashed += 1
    record.save()

    converted = current = 0
    with config.connect() as connection:
        for source, (name, bronze_path, convert) in REFERENCE.items():
            inputs = sorted(
                (entry for entry in entries if entry.source == source),
                key=lambda entry: entry.name,
            )
            if not inputs:
                raise manifest.VerificationError(
                    f"{paths.sources_lock.name}: no file of source {source}"
                )
            output = bronze_path(paths)
            if record.bronze_is_current(name, output, inputs, verify):
                current += 1
                continue
            rows = convert(connection, inputs, paths.data_root, output)
            record.record_bronze(name, output, paths.data_root, inputs, rows)
            record.save()
            converted += 1
            _say(f"converted {name}: {rows:,} rows from {len(inputs)} files")

    per_source = ", ".join(
        f"{sum(entry.source == source for entry in entries)} {name}"
        for source, (name, _, _) in REFERENCE.items()
    )
    _say(
        f"{tier}: {len(entries)} of {len(entries)} reference files verified "
        f"({per_source}); hashed {hashed}, accepted from the manifest {accepted}, "
        f"downloaded {downloads}; bronze converted {converted}, current {current}"
    )
    return 0


# --- coverage report -------------------------------------------------------


def _table(header: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    cells = [[str(value) for value in row] for row in rows]
    widths = [
        max(len(header[i]), *(len(row[i]) for row in cells))
        if cells
        else len(header[i])
        for i in range(len(header))
    ]
    lines = [
        "  ".join(name.ljust(width) for name, width in zip(header, widths, strict=True))
    ]
    lines += [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        for row in cells
    ]
    return ["  " + line.rstrip() for line in lines]


def coverage_report(tier: str) -> list[str]:
    """Coverage and format of the reference files, read from bronze.

    Counts of rows, hours and tokens, and value ranges. No delay minute and no
    flight is read.
    """
    paths = config.paths(tier)
    with config.connect() as connection:
        weather = metar.coverage(connection, paths.bronze_metar)
        airports = sorted({str(row[0]) for row in weather["station_year"]})
        delay = eurocontrol.delay_coverage(
            connection, paths.bronze_airport_delay, airports
        )

    lines = [f"coverage report ({tier})", ""]
    station_year = weather["station_year"]
    shares = [(s, y, h, n, h / n, r) for s, y, h, n, r in station_year]
    by_station: dict[str, dict[int, str]] = {}
    for station, year, _, _, share, _ in shares:
        by_station.setdefault(station, {})[year] = f"{share:.4f}"
    years = sorted({year for _, year, *_ in shares})
    lines.append(
        "METAR: share of hours with at least one report, per station and year "
        f"({len(by_station)} stations)"
    )
    lines += _table(
        ["station", *map(str, years)],
        [
            [station, *(by_station[station].get(year, "none") for year in years)]
            for station in sorted(by_station)
        ],
    )
    missing = [
        (station, year)
        for station in sorted(by_station)
        for year in years
        if year not in by_station[station]
    ]
    low = [row for row in shares if row[4] < COVERAGE_FLOOR]
    lines.append("")
    lines.append(f"Station-years under {COVERAGE_FLOOR:.0%} of hours:")
    if low or missing:
        lines += _table(
            ["station", "year", "hours_with_report", "hours_in_year", "share"],
            [[s, y, h, n, f"{share:.4f}"] for s, y, h, n, share, _ in low]
            + [[s, y, 0, "", "0.0000"] for s, y in missing],
        )
    else:
        lines.append("  none")

    lines.append("")
    lines.append("METAR: fields present, all stations")
    lines += _table(
        [
            "reports",
            "vsby",
            "wxcodes",
            "gust",
            "sknt",
            "gust_below_mean_wind",
        ],
        weather["fields"],
    )
    lines.append("")
    lines.append("METAR: visibility value in statute miles, per station")
    lines += _table(
        [
            "station",
            "min",
            "max",
            "distinct_values",
            "share_at_6.21_or_more",
            "reports_above_6.21",
            "share_missing",
        ],
        weather["visibility"],
    )
    tokens = weather["tokens"]
    lines.append("")
    lines.append(f"METAR: distinct present-weather tokens ({len(tokens)})")
    lines += _table(["token", "reports", "stations"], tokens)
    present = {str(token) for token, _, _ in tokens}
    expected = ("TS", "VCTS", "-SN", "SN", "FZRA", "FG", "BR", "-RA")
    lines.append(
        "  expected tokens: "
        + ", ".join(
            f"{token} {'present' if token in present else 'ABSENT'}"
            for token in expected
        )
    )

    lines.append("")
    lines.append("ATFM delay files: rows, airports and days per year")
    lines += _table(["year", "rows", "airports", "days"], delay["per_year"])
    lines.append("")
    lines.append("ATFM delay files: rows (airport-days) per study or reserve airport")
    per_airport: dict[str, dict[int, int]] = {}
    for icao, year, rows in delay["per_airport_year"]:
        per_airport.setdefault(icao, {})[year] = rows
    delay_years = sorted({year for _, year, _ in delay["per_airport_year"]})
    lines += _table(
        ["airport", *map(str, delay_years)],
        [
            [icao, *(per_airport.get(icao, {}).get(year, 0) for year in delay_years)]
            for icao in airports
        ],
    )
    lines.append("")
    lines.append("ATFM delay files: how empty and zero cells are written")
    encoding = delay["encoding"]
    if encoding:
        keys = list(encoding[0])
        for key in keys[1:]:
            values = ", ".join(f"{row['YEAR']}: {row[key]:,}" for row in encoding)
            lines.append(f"  {key}: {values}")
    return lines


# --- entry point -----------------------------------------------------------


def run(tier: str, only: str | None, verify: bool) -> int:
    """Entry point of ``headwind ingest``. Returns a process exit code."""
    try:
        code = ingest_reference(tier, verify)
        if code == 0 and verify:
            print("\n".join(coverage_report(tier)), flush=True)
    except (
        manifest.VerificationError,
        manifest.IngestError,
        fetch.FetchError,
        schemas.SchemaError,
        duckdb.Error,
    ) as error:
        print(f"ingest: FAILED: {error}", file=sys.stderr, flush=True)
        return 1
    if code != 0 or tier == "official":
        return code
    return opensky.run(tier=tier, only=only, verify=verify)
