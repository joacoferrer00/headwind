"""The source lock and the local manifest. Every row below is invented."""

from __future__ import annotations

import bz2
import gzip
import hashlib
import json
import os
import sys
import threading
from pathlib import Path

import pytest

from headwind import schemas
from headwind.ingest import manifest

TRAFFIC = (
    schemas.AIRPORT_TRAFFIC.header
    + "\n2019,01,JAN,2019-01-01,ZZAA,Alpha,Austria,10,12,22,,,\n"
    + "2019,01,JAN,2019-01-02,ZZAA,Alpha,Austria,11,11,22,,,\n"
).encode()


def _traffic_file(root: Path) -> Path:
    path = root / "reference" / "eurocontrol" / "airport_traffic_2019.csv.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(TRAFFIC, mtime=0))
    return path


def _entry(root: Path, **kwargs: object) -> manifest.LockEntry:
    return manifest.describe(
        _traffic_file(root),
        data_root=root,
        source=schemas.AIRPORT_TRAFFIC.name,
        url="https://example.invalid/airport_traffic_2019.csv",
        hashed=manifest.HASHED_UNCOMPRESSED,
        **kwargs,  # type: ignore[arg-type]
    )


def test_describe_hashes_the_content_inside_the_gzip_container(tmp_path: Path) -> None:
    entry = _entry(tmp_path, retrieved="2026-12-24")
    assert entry.name == "airport_traffic_2019.csv.gz"
    assert entry.path == "reference/eurocontrol/airport_traffic_2019.csv.gz"
    assert entry.sha256 == hashlib.sha256(TRAFFIC).hexdigest()
    assert (entry.bytes, entry.rows, entry.md5) == (len(TRAFFIC), 2, None)
    # A different compression level changes the file and leaves the entry valid.
    (tmp_path / entry.path).write_bytes(gzip.compress(TRAFFIC, compresslevel=1))
    assert manifest.verify(entry, tmp_path).sha256 == entry.sha256


def test_describe_can_hash_the_stored_file_with_md5(tmp_path: Path) -> None:
    path = tmp_path / "apt_dly_2019.csv.bz2"
    packed = bz2.compress((schemas.AIRPORT_DELAY.header + "\n").encode())
    path.write_bytes(packed)
    entry = manifest.describe(
        path,
        data_root=tmp_path,
        source=schemas.AIRPORT_DELAY.name,
        url="https://example.invalid/apt_dly_2019.csv.bz2",
        algorithm="md5",
    )
    assert entry.md5 == hashlib.md5(packed).hexdigest() and entry.sha256 is None
    assert (entry.bytes, entry.rows, entry.hashed) == (len(packed), 0, "file")
    assert entry.checksum == f"md5:{entry.md5}"


def test_lock_round_trip_is_sorted_stable_and_lf(tmp_path: Path) -> None:
    entry = _entry(tmp_path)
    other = manifest.LockEntry(
        name="airports.csv.gz",
        source=schemas.OURAIRPORTS.name,
        path="reference/ourairports/airports.csv.gz",
        url="https://example.invalid/airports.csv",
        bytes=1,
        hashed=manifest.HASHED_UNCOMPRESSED,
        sha256="a" * 64,
        commit="b" * 40,
    )
    lock = tmp_path / "sources.lock.json"
    manifest.write_lock(lock, {other.name: other, entry.name: entry})
    first = lock.read_bytes()
    assert b"\r" not in first and first.endswith(b"\n")
    payload = json.loads(first)
    assert payload["version"] == manifest.LOCK_VERSION
    # Sorted by source, then name; unset fields are left out.
    assert [item["name"] for item in payload["files"]] == [entry.name, other.name]
    assert "md5" not in payload["files"][0] and "commit" not in payload["files"][0]
    assert payload["files"][1]["commit"] == "b" * 40
    read = manifest.read_lock(lock)
    assert read == {entry.name: entry, other.name: other}
    manifest.write_lock(lock, dict(reversed(list(read.items()))))
    assert lock.read_bytes() == first
    assert not (tmp_path / "sources.lock.json.tmp").exists()
    assert manifest.read_lock(tmp_path / "absent.json") == {}


def test_lock_entry_rejects_unknown_source_and_missing_checksum() -> None:
    base = {
        "name": "x.csv.gz",
        "path": "x.csv.gz",
        "url": "u",
        "bytes": 1,
        "hashed": manifest.HASHED_FILE,
    }
    with pytest.raises(ValueError, match="unknown source"):
        manifest.LockEntry(source="nobody", sha256="a" * 64, **base)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="sha256 or an md5"):
        manifest.LockEntry(source=schemas.METAR.name, **base)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="hashed"):
        manifest.LockEntry(
            source=schemas.METAR.name,
            sha256="a" * 64,
            **{**base, "hashed": "half"},  # type: ignore[arg-type]
        )


def test_verify_fails_on_changed_content_missing_file_and_wrong_size(
    tmp_path: Path,
) -> None:
    entry = _entry(tmp_path)
    path = tmp_path / entry.path
    flipped = TRAFFIC.replace(b",10,12,22,", b",10,13,23,")
    assert len(flipped) == len(TRAFFIC)
    path.write_bytes(gzip.compress(flipped))
    with pytest.raises(manifest.VerificationError, match="sha256"):
        manifest.verify(entry, tmp_path)
    path.write_bytes(gzip.compress(TRAFFIC[:-10]))
    with pytest.raises(manifest.VerificationError, match="bytes"):
        manifest.verify(entry, tmp_path)
    path.unlink()
    with pytest.raises(manifest.VerificationError, match="missing"):
        manifest.verify(entry, tmp_path)


def test_count_rows_counts_records_and_keeps_quoted_line_breaks(tmp_path: Path) -> None:
    path = tmp_path / "airports.csv"
    path.write_bytes(b'"id","name"\n1,"Alpha\nInternational"\n2,"Beta, Regional"\n')
    assert manifest.count_rows(path) == 2
    (tmp_path / "empty.csv").write_bytes(b"")
    assert manifest.count_rows(tmp_path / "empty.csv") == 0


def test_manifest_accepts_a_verified_file_until_it_is_touched(tmp_path: Path) -> None:
    entry = _entry(tmp_path)
    path = tmp_path / entry.path
    record = manifest.Manifest.load(tmp_path / "manifest.json")
    assert not record.accepts(entry, tmp_path)
    record.record_file(entry, tmp_path)
    record.save()

    reloaded = manifest.Manifest.load(tmp_path / "manifest.json")
    assert reloaded.accepts(entry, tmp_path)
    saved = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    stored = saved["files"][0]
    assert stored["rows"] == 2 and stored["checksum"] == entry.checksum
    assert stored["schema_hash"] == manifest.schema_hash(schemas.AIRPORT_TRAFFIC)
    assert set(stored["tools"]) == {"python", "duckdb"}

    # Same bytes, later modification time: hash again.
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    assert not reloaded.accepts(entry, tmp_path)
    reloaded.record_file(entry, tmp_path)
    assert reloaded.accepts(entry, tmp_path)
    # A lock entry with another checksum is a different file.
    changed = manifest.LockEntry(**{**entry.__dict__, "sha256": "c" * 64})
    assert not reloaded.accepts(changed, tmp_path)
    path.unlink()
    assert not reloaded.accepts(entry, tmp_path)


def test_manifest_rejects_a_file_read_with_an_older_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = _entry(tmp_path)
    record = manifest.Manifest.load(tmp_path / "manifest.json")
    record.record_file(entry, tmp_path)
    assert record.accepts(entry, tmp_path)
    spec = schemas.AIRPORT_TRAFFIC
    retyped = schemas.SourceSpec(
        name=spec.name,
        columns=(*spec.columns[:-1], (spec.columns[-1][0], "BIGINT")),
    )
    monkeypatch.setitem(schemas.SPECS, spec.name, retyped)
    assert not record.accepts(entry, tmp_path)


def test_bronze_is_current_only_for_the_same_inputs(tmp_path: Path) -> None:
    entry = _entry(tmp_path)
    output = tmp_path / "bronze" / "eurocontrol" / "airport_traffic.parquet"
    record = manifest.Manifest.load(tmp_path / "manifest.json")
    assert not record.bronze_is_current("airport_traffic", output, [entry])
    output.parent.mkdir(parents=True)
    output.write_bytes(b"PAR1")
    record.record_bronze("airport_traffic", output, tmp_path, [entry], rows=2)
    assert record.bronze_is_current("airport_traffic", output, [entry])
    assert record.bronze["airport_traffic"]["path"] == (
        "bronze/eurocontrol/airport_traffic.parquet"
    )
    republished = manifest.LockEntry(**{**entry.__dict__, "sha256": "d" * 64})
    assert not record.bronze_is_current("airport_traffic", output, [republished])
    assert not record.bronze_is_current("airport_traffic", output, [])
    output.unlink()
    assert not record.bronze_is_current("airport_traffic", output, [entry])


def test_every_source_has_a_converter_hash() -> None:
    hashes = {source: manifest.converter_hash(source) for source in schemas.SPECS}
    # The two EUROCONTROL sources share one module.
    assert len(set(hashes.values())) == len(hashes) - 1


def test_verify_compares_the_bronze_file_with_its_recorded_checksum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = _entry(tmp_path)
    output = tmp_path / "bronze" / "eurocontrol" / "airport_traffic.parquet"
    record = manifest.Manifest.load(tmp_path / "manifest.json")
    output.parent.mkdir(parents=True)
    output.write_bytes(b"PAR1")
    record.record_bronze("airport_traffic", output, tmp_path, [entry], rows=2)
    assert record.bronze_is_current("airport_traffic", output, [entry], verify=True)
    # The file is replaced after its conversion: the record no longer describes it.
    output.write_bytes(b"PAR1 and something else")
    assert record.bronze_is_current("airport_traffic", output, [entry])
    assert not record.bronze_is_current("airport_traffic", output, [entry], verify=True)
    # An edit that keeps the size is found too.
    output.write_bytes(b"PAR2")
    assert not record.bronze_is_current("airport_traffic", output, [entry], verify=True)
    output.write_bytes(b"PAR1")
    assert record.bronze_is_current("airport_traffic", output, [entry], verify=True)
    # Another DuckDB version converts again, with or without --verify.
    versions = manifest.tool_versions()
    monkeypatch.setattr(
        manifest, "tool_versions", lambda: versions | {"duckdb": "0.0.0"}
    )
    assert not record.bronze_is_current("airport_traffic", output, [entry])


def test_schema_hash_follows_names_types_and_null_markers() -> None:
    spec = schemas.METAR
    same = schemas.SourceSpec(
        spec.name, spec.columns, spec.nullstr, spec.timestampformat
    )
    assert manifest.schema_hash(same) == manifest.schema_hash(spec)
    other_null = schemas.SourceSpec(
        spec.name, spec.columns, ("",), spec.timestampformat
    )
    assert manifest.schema_hash(other_null) != manifest.schema_hash(spec)
    assert len({manifest.schema_hash(s) for s in schemas.SPECS.values()}) == len(
        schemas.SPECS
    )


def test_a_reader_that_lets_go_does_not_stop_a_write(tmp_path: Path) -> None:
    """On Windows an open handle makes ``os.replace`` fail while it lasts."""
    path = tmp_path / "manifest.json"
    manifest.write_json(path, {"a": 1})
    reader = path.open("rb")
    threading.Timer(0.3, reader.close).start()
    manifest.write_json(path, {"a": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 2}


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows locks open files")
def test_a_reader_that_stays_still_fails_the_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manifest, "REPLACE_WAIT_SECONDS", 0.1)
    path = tmp_path / "manifest.json"
    manifest.write_json(path, {"a": 1})
    with path.open("rb"), pytest.raises(PermissionError):
        manifest.write_json(path, {"a": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
