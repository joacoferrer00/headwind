"""The source lock and the local manifest.

Two files with two jobs:

- ``sources.lock.json`` (committed for the real data root, written by the
  generator for the demo root) is the list of source files a tier is made of:
  name, source, relative path, download address, size and checksum, and the row
  count once known. A file that is not in the lock is not read.
- ``manifest.json`` (local, ignored) records what this machine verified and
  converted: the checksum that was computed, the rows that were read, the spec
  the file was read with, and each bronze file with the inputs it was built
  from. A file the manifest already accepts is not hashed again, and a bronze
  file whose inputs did not change is not rebuilt.

Every write goes to a ``.tmp`` sibling first and is moved into place with
``os.replace``, so a killed run never leaves a half-written file behind.
"""

from __future__ import annotations

import bz2
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import platform
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, Final

import duckdb

from headwind import schemas

LOCK_VERSION: Final = 1
MANIFEST_VERSION: Final = 1
CHUNK: Final = 1 << 20

# What the checksum and the byte count of a lock entry describe.
HASHED_FILE: Final = "file"  # the stored file, byte for byte
HASHED_UNCOMPRESSED: Final = "uncompressed"  # the content inside a gzip container
HASHED: Final = (HASHED_FILE, HASHED_UNCOMPRESSED)

# Windows refuses to replace a file while another process holds it open, as an
# antivirus or an indexer does for a moment after each write (WinError 5 or 32).
REPLACE_WAIT_SECONDS: Final = 5.0


class VerificationError(RuntimeError):
    """A source file is missing or differs from its lock entry."""


class IngestError(RuntimeError):
    """A source file broke a rule its bronze copy depends on."""


@dataclass(frozen=True)
class Digest:
    """Size and checksums of the hashed content of one file."""

    bytes: int
    sha256: str
    md5: str


@dataclass(frozen=True)
class LockEntry:
    """One source file of a tier.

    ``path`` is relative to the tier's data root, with forward slashes. ``bytes``
    and the checksum describe the stored file (``hashed = "file"``) or the
    content inside its gzip container (``hashed = "uncompressed"``). The second
    form is used for files this project compresses itself, because gzip output
    differs between zlib builds while the content does not.
    """

    name: str
    source: str
    path: str
    url: str
    bytes: int
    hashed: str
    sha256: str | None = None
    md5: str | None = None
    rows: int | None = None
    commit: str | None = None
    retrieved: str | None = None

    def __post_init__(self) -> None:
        if self.hashed not in HASHED:
            raise ValueError(f"{self.name}: hashed must be one of {HASHED}")
        if self.sha256 is None and self.md5 is None:
            raise ValueError(f"{self.name}: a lock entry needs a sha256 or an md5")
        if self.source not in schemas.SPECS:
            raise ValueError(f"{self.name}: unknown source {self.source!r}")

    @property
    def checksum(self) -> str:
        """The checksum with its algorithm, for messages and bronze inputs."""
        if self.sha256 is not None:
            return f"sha256:{self.sha256}"
        return f"md5:{self.md5}"


@dataclass(frozen=True)
class Planned:
    """A source file the real data root is expected to hold, before it is
    downloaded: where it comes from and where it is stored."""

    name: str
    source: str
    path: str
    url: str
    hashed: str
    commit: str | None = None


def _replace(temporary: Path, path: Path) -> None:
    """``os.replace`` that waits a bounded time for another reader to let go."""
    deadline = time.monotonic() + REPLACE_WAIT_SECONDS
    while True:
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Write JSON with sorted keys and LF endings, atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    _replace(temporary, path)


def open_content(path: Path) -> gzip.GzipFile | bz2.BZ2File | io.BufferedReader:
    """Open the content of a plain, gzip or bzip2 file as bytes."""
    if path.suffix == ".gz":
        return gzip.open(path, "rb")
    if path.suffix == ".bz2":
        return bz2.open(path, "rb")
    return path.open("rb")


def digest(path: Path, hashed: str = HASHED_FILE) -> Digest:
    """Hash a file as stored, or the content inside its gzip container."""
    sha256, md5, size = hashlib.sha256(), hashlib.md5(), 0
    uncompressed = hashed == HASHED_UNCOMPRESSED
    with open_content(path) if uncompressed else path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            sha256.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    return Digest(bytes=size, sha256=sha256.hexdigest(), md5=md5.hexdigest())


def count_rows(path: Path) -> int:
    """Data records of a CSV file (header excluded), counted with the csv module.

    This count is independent of DuckDB, so comparing the two catches a reader
    that drops or splits records. Quoted line breaks count as part of a record.
    """
    with open_content(path) as binary:
        text = io.TextIOWrapper(binary, encoding="utf-8", newline="")
        records = sum(1 for _ in csv.reader(text))
    return max(records - 1, 0)


def describe(
    path: Path,
    *,
    data_root: Path,
    source: str,
    url: str,
    hashed: str = HASHED_FILE,
    algorithm: str = "sha256",
    rows: bool = True,
    commit: str | None = None,
    retrieved: str | None = None,
) -> LockEntry:
    """Build the lock entry of a file that exists under ``data_root``.

    ``algorithm`` picks the checksum that is recorded: ``sha256`` for files this
    project stores, ``md5`` for files whose publisher lists an md5.
    """
    if algorithm not in ("sha256", "md5"):
        raise ValueError(f"unknown algorithm {algorithm!r}")
    found = digest(path, hashed)
    return LockEntry(
        name=path.name,
        source=source,
        path=path.resolve().relative_to(data_root.resolve()).as_posix(),
        url=url,
        bytes=found.bytes,
        hashed=hashed,
        sha256=found.sha256 if algorithm == "sha256" else None,
        md5=found.md5 if algorithm == "md5" else None,
        rows=count_rows(path) if rows else None,
        commit=commit,
        retrieved=retrieved,
    )


def read_lock(path: Path) -> dict[str, LockEntry]:
    """Lock entries by file name. A missing lock file is an empty lock."""
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("version") != LOCK_VERSION:
        raise VerificationError(f"{path.name}: unsupported lock version")
    entries = [LockEntry(**item) for item in payload["files"]]
    by_name = {entry.name: entry for entry in entries}
    if len(by_name) != len(entries):
        raise VerificationError(f"{path.name}: a file name appears twice")
    return by_name


def write_lock(path: Path, entries: Mapping[str, LockEntry]) -> None:
    """Write the lock sorted by source and name. Unset fields are left out."""
    files = [
        {key: value for key, value in asdict(entry).items() if value is not None}
        for entry in sorted(entries.values(), key=lambda e: (e.source, e.name))
    ]
    write_json(path, {"version": LOCK_VERSION, "files": files})


def verify(entry: LockEntry, data_root: Path) -> Digest:
    """Hash the file of a lock entry and raise unless size and checksum agree."""
    path = data_root / entry.path
    if not path.is_file():
        raise VerificationError(f"{entry.name}: file is missing ({entry.path})")
    found = digest(path, entry.hashed)
    if found.bytes != entry.bytes:
        raise VerificationError(
            f"{entry.name}: {found.bytes} bytes, the lock says {entry.bytes}"
        )
    if entry.sha256 is not None and found.sha256 != entry.sha256:
        raise VerificationError(
            f"{entry.name}: sha256 {found.sha256}, the lock says {entry.sha256}"
        )
    if entry.md5 is not None and found.md5 != entry.md5:
        raise VerificationError(
            f"{entry.name}: md5 {found.md5}, the lock says {entry.md5}"
        )
    return found


def schema_hash(spec: schemas.SourceSpec) -> str:
    """A short hash of the column names, order and types a file was read with."""
    text = ";".join(f"{name}:{dtype}" for name, dtype in spec.columns)
    text += "|" + ",".join(spec.nullstr) + "|" + (spec.timestampformat or "")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# Source spec name -> the module of this package that converts its files.
CONVERTERS: Final = {
    schemas.AIRPORT_TRAFFIC.name: "eurocontrol.py",
    schemas.AIRPORT_DELAY.name: "eurocontrol.py",
    schemas.METAR.name: "metar.py",
    schemas.OURAIRPORTS.name: "ourairports.py",
    schemas.FLIGHTS.name: "opensky.py",
}


def converter_hash(source: str) -> str:
    """A short hash of the code that turns the files of a source into bronze.

    Covers the converter module, this module (the shared reader and writer) and
    the column specs, with LF line endings. Any edit there converts again.
    """
    here = Path(__file__).resolve().parent
    found = hashlib.sha256()
    for path in (
        here / CONVERTERS[source],
        here / "manifest.py",
        Path(schemas.__file__),
    ):
        found.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return found.hexdigest()[:16]


def tool_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "duckdb": metadata.version("duckdb"),
    }


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Manifest:
    """What this machine verified and converted, kept in ``manifest.json``.

    ``files`` holds one record per verified source file, ``bronze`` one record
    per converted output. Both are lists in the JSON file, sorted by name, so a
    DuckDB ``read_json`` can unnest them.
    """

    path: Path
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    bronze: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> Manifest:
        if not path.exists():
            return cls(path=path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("version") != MANIFEST_VERSION:
            return cls(path=path)
        return cls(
            path=path,
            files={item["name"]: item for item in payload.get("files", [])},
            bronze={item["name"]: item for item in payload.get("bronze", [])},
        )

    def save(self) -> None:
        write_json(
            self.path,
            {
                "version": MANIFEST_VERSION,
                "files": [self.files[name] for name in sorted(self.files)],
                "bronze": [self.bronze[name] for name in sorted(self.bronze)],
            },
        )

    def accepts(self, entry: LockEntry, data_root: Path) -> bool:
        """True when the file was verified against this lock entry and has not
        been touched since (same size and modification time), and was read with
        the current spec of its source."""
        record = self.files.get(entry.name)
        path = data_root / entry.path
        if record is None or not path.is_file():
            return False
        stat = path.stat()
        return bool(
            record.get("checksum") == entry.checksum
            and record.get("bytes") == entry.bytes
            and record.get("file_size") == stat.st_size
            and record.get("file_mtime_ns") == stat.st_mtime_ns
            and record.get("schema_hash") == schema_hash(schemas.SPECS[entry.source])
        )

    def record_file(
        self,
        entry: LockEntry,
        data_root: Path,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        """Record a file that was just verified against its lock entry."""
        stat = (data_root / entry.path).stat()
        record: dict[str, Any] = {
            "name": entry.name,
            "source": entry.source,
            "path": entry.path,
            "bytes": entry.bytes,
            "hashed": entry.hashed,
            "checksum": entry.checksum,
            "rows": entry.rows,
            "schema_hash": schema_hash(schemas.SPECS[entry.source]),
            "file_size": stat.st_size,
            "file_mtime_ns": stat.st_mtime_ns,
            "retrieved_at": entry.retrieved,
            "verified_at": _now(),
            "tools": tool_versions(),
        }
        record.update(extra or {})
        self.files[entry.name] = record

    def bronze_is_current(
        self,
        name: str,
        output: Path,
        entries: Sequence[LockEntry],
        verify: bool = False,
    ) -> bool:
        """True when the bronze file exists and was built from exactly these
        inputs, with the current spec, the current converter code and the
        installed DuckDB version.

        With ``verify`` the file on disk must also have the sha256 recorded
        when it was converted, so a file that was edited, replaced or cut short
        is converted again.
        """
        record = self.bronze.get(name)
        if not (
            record is not None
            and output.is_file()
            and record.get("inputs") == _inputs(entries)
            and record.get("schema_hash") == _schema_hashes(entries)
            and record.get("converter_hash") == _converter_hashes(entries)
            and record.get("tools", {}).get("duckdb") == tool_versions()["duckdb"]
        ):
            return False
        return not verify or (
            record.get("bytes") == output.stat().st_size
            and record.get("sha256") == digest(output).sha256
        )

    def record_bronze(
        self,
        name: str,
        output: Path,
        data_root: Path,
        entries: Sequence[LockEntry],
        rows: int,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        record: dict[str, Any] = {
            "name": name,
            "path": output.resolve().relative_to(data_root.resolve()).as_posix(),
            "inputs": _inputs(entries),
            "schema_hash": _schema_hashes(entries),
            "converter_hash": _converter_hashes(entries),
            "rows": rows,
            "bytes": output.stat().st_size,
            "sha256": digest(output).sha256,
            "converted_at": _now(),
            "tools": tool_versions(),
        }
        record.update(extra or {})
        self.bronze[name] = record


def _inputs(entries: Sequence[LockEntry]) -> dict[str, str]:
    return {entry.name: entry.checksum for entry in entries}


def _schema_hashes(entries: Sequence[LockEntry]) -> str:
    sources = sorted({entry.source for entry in entries})
    return ",".join(schema_hash(schemas.SPECS[source]) for source in sources)


def _converter_hashes(entries: Sequence[LockEntry]) -> str:
    return ",".join(
        converter_hash(source) for source in sorted({entry.source for entry in entries})
    )


# --- bronze conversion helpers, shared by the source modules ---------------


def load_csv_files(
    connection: duckdb.DuckDBPyConnection,
    spec: schemas.SourceSpec,
    files: Sequence[tuple[LockEntry, Path]],
    table: str,
) -> None:
    """Read files with the pinned spec into one temporary table, each row tagged
    with its ``source_file``. The header contract is checked first, and the rows
    read from each file must equal the row count in its lock entry."""
    selects = []
    for entry, path in files:
        spec.check_file(path)
        selects.append(
            f"select *, '{entry.name}' as source_file from {spec.read_csv_sql(path)}"
        )
    connection.execute(
        f"create or replace temporary table {table} as " + " union all ".join(selects)
    )
    counts: dict[str, int] = dict(
        connection.execute(
            f"select source_file, count(*) from {table} group by 1"
        ).fetchall()
    )
    for entry, _ in files:
        if entry.rows is not None and counts.get(entry.name, 0) != entry.rows:
            raise IngestError(
                f"{entry.name}: read {counts.get(entry.name, 0)} rows, "
                f"the lock says {entry.rows}"
            )


def require_zero(
    connection: duckdb.DuckDBPyConnection, count_sql: str, message: str
) -> None:
    """Raise unless a ``select count(*)`` of offending rows returns 0."""
    bad = scalar(connection, count_sql)
    if bad:
        raise IngestError(f"{message}: {bad} rows")


def scalar(connection: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = connection.execute(sql).fetchone()
    return int(row[0]) if row is not None and row[0] is not None else 0


def write_parquet(
    connection: duckdb.DuckDBPyConnection, select_sql: str, output: Path
) -> None:
    """COPY a query to ``<output>.tmp`` as zstd Parquet and move it into place.

    Rows are sorted by every column. The sessions run on several threads with
    ``preserve_insertion_order`` off, so without a sort the row order, and with
    it the bytes of the file, would change between two conversions.
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    connection.execute(
        f"copy ({select_sql} order by all) to '{temporary.as_posix()}' "
        "(format parquet, compression zstd)"
    )
    os.replace(temporary, output)
