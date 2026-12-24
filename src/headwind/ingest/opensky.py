"""OpenSky flight lists to bronze Parquet, one monthly file at a time.

The source is Zenodo record 7923702: 48 monthly ``flightlist_*.csv.gz`` files,
2019-01 to 2022-12, each listed by the Zenodo API with its size and md5. Those
48 listings are the flight entries of ``sources.lock.json``. On the real data
root a file found in ``raw/flights/`` is adopted when its md5 equals the lock,
and a file that is absent is downloaded and must match. The demo root holds the
files and the lock written by the generator, and nothing is downloaded.

Per file: verify the checksum, copy 9 of the 16 columns to
``bronze/flights/month=YYYY-MM/flights.parquet.tmp``, validate the copy and
only then move it into place. The validation is three counts:

- the rows of the Parquet file equal the records of the CSV file, counted
  without DuckDB, and equal the rows in the lock once the lock knows them;
- every ``day`` lies inside the month of the file name;
- the distinct days are the calendar days of that month minus the days listed
  for this source in the ``known_source_gaps`` seed.

After the first verified conversion the rows of the month are written into the
lock, and every later conversion has to reproduce them. A month whose file and
bronze copy the manifest already accepts is skipped. ``--verify`` hashes every
file again and compares each bronze file with its manifest record.

The rows are covered by the OpenSky terms of use. They stay in ``raw/`` and
``bronze/``, which are ignored by git, and no message printed here quotes one.
"""

from __future__ import annotations

import calendar
import concurrent.futures
import csv
import dataclasses
import datetime as dt
import gzip
import json
import os
import sys
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Final

import duckdb

from headwind import config, schemas
from headwind.ingest import fetch, manifest

RECORD_ID: Final = 7923702
RECORD_URL: Final = f"https://zenodo.org/api/records/{RECORD_ID}"
GAPS_SEED: Final = "seeds/known_source_gaps.csv"

_ERRORS: Final = (
    manifest.VerificationError,
    manifest.IngestError,
    fetch.FetchError,
    schemas.SchemaError,
    duckdb.Error,
)


def _say(message: str) -> None:
    print(f"ingest: {message}", flush=True)


def _fail(error: Exception, label: str = "") -> None:
    # DuckDB quotes the offending source line in its CSV errors. Only the first
    # line of the message (error kind and line number) is printed, so that no
    # source row reaches a terminal log.
    text = str(error)
    if isinstance(error, duckdb.Error):
        text = text.splitlines()[0] if text else type(error).__name__
    print(f"ingest: FAILED: {label}{text}", file=sys.stderr, flush=True)


def file_url(name: str) -> str:
    return f"{RECORD_URL}/files/{name}/content"


def months() -> list[str]:
    """The 48 months of the study period as ``YYYY-MM``."""
    return [
        f"{year}-{month:02d}" for year in config.STUDY_YEARS for month in range(1, 13)
    ]


def file_month(name: str) -> str:
    """The month a flight file covers, from ``flightlist_YYYYMMDD_YYYYMMDD.csv.gz``.

    The name has to start on the first day of a month and end inside the same
    month. One published file ends a day early (2021-05-30).
    """
    match = config.FLIGHTS_FILE_RE.match(name)
    try:
        if match is None:
            raise ValueError
        first, last = (
            dt.datetime.strptime(part, "%Y%m%d").date() for part in match.groups()
        )
    except ValueError:
        raise manifest.IngestError(f"{name}: not a monthly flight file name") from None
    if first.day != 1 or (first.year, first.month) != (last.year, last.month):
        raise manifest.IngestError(
            f"{name}: the name does not cover one calendar month from its first day"
        )
    return f"{first:%Y-%m}"


def month_days(month: str) -> list[dt.date]:
    """Every calendar day of a ``YYYY-MM`` month."""
    year, number = int(month[:4]), int(month[5:])
    return [
        dt.date(year, number, day)
        for day in range(1, calendar.monthrange(year, number)[1] + 1)
    ]


def known_gaps() -> frozenset[dt.date]:
    """Days the publisher left out of the flight files, from the dbt seed.

    The same seed feeds ``mart_capture_month``, so the days excused here are the
    days taken out of the official denominator there.
    """
    path = config.root() / config.DBT_PROJECT_DIR / GAPS_SEED
    if not path.is_file():
        raise manifest.IngestError(f"{GAPS_SEED}: the seed is missing")
    with path.open(encoding="utf-8", newline="") as handle:
        return frozenset(
            dt.date.fromisoformat(row["gap_date"])
            for row in csv.DictReader(handle)
            if row["source"] == schemas.FLIGHTS.name
        )


def count_records(path: Path) -> int:
    """Data records of a gzip CSV file (header excluded), counted as line breaks.

    No field is parsed, so the count is independent of the DuckDB reader. A
    quoted line break would make it differ from the reader's count, and the
    conversion then stops, which is the safe side.
    """
    lines, last = 0, b"\n"
    with gzip.open(path, "rb") as handle:
        while chunk := handle.read(manifest.CHUNK):
            lines += chunk.count(b"\n")
            last = chunk[-1:]
    return max(lines + (last != b"\n") - 1, 0)


def entries_from_record(
    record: Mapping[str, Any], retrieved: str
) -> dict[str, manifest.LockEntry]:
    """Lock entries of the flight files listed in a Zenodo record, by file name.

    Size and md5 are the publisher's, taken from the listing and from no local
    file. The record also lists a licence text and a readme, which are skipped.
    """
    entries: dict[str, manifest.LockEntry] = {}
    for item in record["files"]:
        name = str(item["key"])
        if config.FLIGHTS_FILE_RE.match(name) is None:
            continue
        algorithm, _, checksum = str(item["checksum"]).partition(":")
        if algorithm != "md5" or not checksum:
            raise manifest.VerificationError(f"{name}: the record lists no md5")
        entries[name] = manifest.LockEntry(
            name=name,
            source=schemas.FLIGHTS.name,
            path=f"raw/flights/{name}",
            url=file_url(name),
            bytes=int(item["size"]),
            hashed=manifest.HASHED_FILE,
            md5=checksum,
            retrieved=retrieved,
        )
    return entries


def read_record() -> dict[str, Any]:
    """The Zenodo record as published now (one GET, nothing is kept on disk)."""
    staging = config.root() / str(config.DUCKDB_SETTINGS["temp_directory"]) / "fetch"
    staging.mkdir(parents=True, exist_ok=True)
    staged = staging / f"zenodo_{RECORD_ID}.json"
    staged.with_name(staged.name + ".part").unlink(missing_ok=True)
    try:
        fetch.fetch(RECORD_URL, staged)
        record: dict[str, Any] = json.loads(staged.read_text(encoding="utf-8"))
    finally:
        staged.unlink(missing_ok=True)
    return record


def flight_entries(
    tier: str, paths: config.TierPaths, lock: dict[str, manifest.LockEntry]
) -> dict[str, manifest.LockEntry]:
    """The flight entries of the lock by month: exactly one file per study month.

    A real lock without any flight entry is a first pull: the file list is read
    from the Zenodo record and written to the lock before any file is hashed.
    """
    listed = [entry for entry in lock.values() if entry.source == schemas.FLIGHTS.name]
    first_pull = not listed
    if first_pull:
        if tier != "full":
            raise manifest.VerificationError(
                f"{paths.sources_lock.name}: no flight file listed for the {tier} "
                "tier, run `headwind synth` first"
            )
        _say(f"reading the file list of Zenodo record {RECORD_ID}")
        today = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
        listed = list(entries_from_record(read_record(), today).values())

    by_month: dict[str, manifest.LockEntry] = {}
    for entry in listed:
        month = file_month(entry.name)
        if month in by_month:
            raise manifest.VerificationError(
                f"{paths.sources_lock.name}: two flight files for {month}"
            )
        by_month[month] = entry
    expected = months()
    if sorted(by_month) != expected:
        missing = [month for month in expected if month not in by_month]
        unexpected = sorted(set(by_month) - set(expected))
        raise manifest.VerificationError(
            f"{paths.sources_lock.name}: {len(by_month)} flight months listed, "
            f"expected {len(expected)} (missing {missing}, unexpected {unexpected})"
        )
    if first_pull:
        lock.update({entry.name: entry for entry in listed})
        manifest.write_lock(paths.sources_lock, lock)
    return by_month


def _unlisted_files(
    paths: config.TierPaths, entries: Iterable[manifest.LockEntry]
) -> list[str]:
    if not paths.raw_flights.is_dir():
        return []
    listed = {(paths.data_root / entry.path).resolve() for entry in entries}
    return sorted(
        path.relative_to(paths.data_root).as_posix()
        for path in paths.raw_flights.iterdir()
        if path.is_file()
        and not path.name.endswith((".part", ".tmp"))
        and path.resolve() not in listed
    )


def convert_month(
    connection: duckdb.DuckDBPyConnection,
    entry: manifest.LockEntry,
    month: str,
    source: Path,
    output: Path,
    gaps: frozenset[dt.date],
) -> tuple[int, int]:
    """Copy one month file to Parquet and validate the copy before it is accepted.

    Returns the rows and the distinct days. On any failure the temporary file is
    removed and a bronze file from an earlier run stays as it was.
    """
    spec = schemas.FLIGHTS
    spec.check_file(source)
    days = month_days(month)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    columns = ", ".join(schemas.FLIGHTS_BRONZE_COLUMNS)
    copied = f"read_parquet('{temporary.as_posix()}')"
    try:
        # The record count reads the same file on a second thread while DuckDB
        # converts it. gzip releases the interpreter lock while it inflates.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            counting = pool.submit(count_records, source)
            connection.execute(
                f"copy (select {columns} from {spec.read_csv_sql(source)}) "
                f"to '{temporary.as_posix()}' (format parquet, compression zstd)"
            )
            csv_rows = counting.result()
        rows = manifest.scalar(connection, f"select count(*) from {copied}")
        if rows != csv_rows:
            raise manifest.IngestError(
                f"{entry.name}: {rows} rows in Parquet, {csv_rows} records in the "
                "CSV file"
            )
        if entry.rows is not None and rows != entry.rows:
            raise manifest.IngestError(
                f"{entry.name}: read {rows} rows, the lock says {entry.rows}"
            )
        manifest.require_zero(
            connection,
            f"select count(*) from {copied} where day is null or cast(day as date) "
            f"not between date '{days[0]}' and date '{days[-1]}'",
            f"{entry.name}: day missing or outside {month}",
        )
        found = {
            row[0]
            for row in connection.execute(
                f"select distinct cast(day as date) from {copied}"
            ).fetchall()
        }
        expected = set(days) - gaps
        if found != expected:
            absent = sorted(str(day) for day in expected - found)
            excused = sorted(str(day) for day in found - expected)
            raise manifest.IngestError(
                f"{entry.name}: {len(found)} distinct days, expected {len(expected)} "
                f"(days without a row and not in known_source_gaps: {absent}; days "
                f"listed as a gap that hold rows: {excused})"
            )
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return rows, len(found)


def _ingest_month(
    connection: duckdb.DuckDBPyConnection,
    tier: str,
    paths: config.TierPaths,
    month: str,
    by_month: dict[str, manifest.LockEntry],
    lock: dict[str, manifest.LockEntry],
    record: manifest.Manifest,
    gaps: frozenset[dt.date],
    verify: bool,
) -> dict[str, int]:
    """Verify and, when needed, convert one month. Returns what was done."""
    entry = by_month[month]
    source = paths.data_root / entry.path
    output = paths.bronze_flights_month(month)
    name = f"flights_{month}"
    done = {"hashed": 0, "accepted": 0, "downloaded": 0, "converted": 0, "current": 0}

    accepted = not verify and record.accepts(entry, paths.data_root)
    if accepted:
        done["accepted"] = 1
    else:
        if tier == "full" and not source.is_file():
            _say(f"downloading {entry.name}")
            source.parent.mkdir(parents=True, exist_ok=True)
            fetch.fetch(entry.url, source, md5=entry.md5, sha256=entry.sha256)
            done["downloaded"] = 1
        manifest.verify(entry, paths.data_root)
        done["hashed"] = 1

    # What the bronze file was validated against, beside its input: the kept
    # columns and the gap days of the month. A change in either converts again.
    checked_against = {
        "columns": list(schemas.FLIGHTS_BRONZE_COLUMNS),
        "gap_days": sorted(str(day) for day in gaps if f"{day:%Y-%m}" == month),
    }
    bronze = record.bronze.get(name, {})
    current = (
        record.bronze_is_current(name, output, [entry], verify)
        and all(bronze.get(key) == value for key, value in checked_against.items())
        and (entry.rows is None or bronze.get("rows") == entry.rows)
    )
    if current and verify:
        current = bronze.get("rows") == manifest.scalar(
            connection, f"select count(*) from read_parquet('{output.as_posix()}')"
        )
    if current:
        done["current"] = 1
    else:
        started = time.perf_counter()
        rows, distinct_days = convert_month(
            connection, entry, month, source, output, gaps
        )
        record.record_bronze(
            name,
            output,
            paths.data_root,
            [entry],
            rows,
            extra={"month": month, "distinct_days": distinct_days, **checked_against},
        )
        done["converted"] = 1
        _say(
            f"flights {month}: {rows:,} rows, {distinct_days} days, converted in "
            f"{time.perf_counter() - started:.1f} s"
        )

    bronze = record.bronze[name]
    if entry.rows is None:
        # First verified conversion of this month: the lock learns its rows.
        entry = dataclasses.replace(entry, rows=int(bronze["rows"]))
        by_month[month] = lock[entry.name] = entry
        manifest.write_lock(paths.sources_lock, lock)
    facts = {
        "month": month,
        "rows": bronze["rows"],
        "distinct_days": bronze["distinct_days"],
    }
    if accepted:
        record.files[entry.name].update(facts)
    else:
        record.record_file(entry, paths.data_root, extra=facts)
    if not (accepted and current):
        record.save()
    return done


def run(tier: str, only: str | None, verify: bool) -> int:
    """Flight part of ``headwind ingest``. Returns a process exit code.

    Without ``--only`` the code is 0 only when all 48 months verify. A month
    that fails is reported and the remaining months are still processed.
    """
    paths = config.paths(tier)
    try:
        if only is not None and only not in months():
            raise manifest.VerificationError(
                f"--only {only}: expected a month from {months()[0]} to "
                f"{months()[-1]} as YYYY-MM"
            )
        lock = manifest.read_lock(paths.sources_lock)
        by_month = flight_entries(tier, paths, lock)
        unlisted = _unlisted_files(paths, by_month.values())
        if unlisted:
            raise manifest.VerificationError(
                f"flight files that are not in {paths.sources_lock.name}: {unlisted}"
            )
        gaps = known_gaps()
    except _ERRORS as error:
        _fail(error)
        return 1

    wanted = [only] if only is not None else months()
    record = manifest.Manifest.load(paths.manifest)
    totals = {"hashed": 0, "accepted": 0, "downloaded": 0, "converted": 0, "current": 0}
    failed: list[str] = []
    with config.connect() as connection:
        for month in wanted:
            try:
                done = _ingest_month(
                    connection, tier, paths, month, by_month, lock, record, gaps, verify
                )
            except _ERRORS as error:
                _fail(error, f"flights {month}: ")
                failed.append(month)
                continue
            for key, value in done.items():
                totals[key] += value

    scope = f" (--only {only})" if only is not None else ""
    _say(
        f"{tier}: {len(wanted) - len(failed)} of {len(wanted)} flight months "
        f"verified{scope}; hashed {totals['hashed']}, accepted from the manifest "
        f"{totals['accepted']}, downloaded {totals['downloaded']}; bronze converted "
        f"{totals['converted']}, current {totals['current']}"
    )
    if failed:
        print(
            f"ingest: FAILED: flight months {failed}",
            file=sys.stderr,
            flush=True,
        )
        return 1
    return 0
