"""Flight ingest on a tiny invented world: verify, convert, validate, rerun.

48 month files with one flight per calendar day are written under a temporary
root, with a lock built by ``manifest.describe``. Every row is invented here.
Nothing is downloaded: the two tests of the real data root replace the record
reader and the downloader.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import shutil
from pathlib import Path

import pytest

from headwind import config, schemas
from headwind.ingest import manifest, opensky

GAP_DAY = dt.date(2021, 5, 31)
GAPS_HEADER = "source,gap_date,evidence\n"
GAP_ROW = f"{schemas.FLIGHTS.name},{GAP_DAY},invented gap\n"


def _line(
    day: dt.date, origin: str = "ZZAA", arrival_day: dt.date | None = None
) -> str:
    """One invented flight that lands on ``day`` (or on ``arrival_day``)."""
    stamp = f"{arrival_day or day} 00:00:00+00:00"
    return (
        f"TST{day:%d%m},,abc{day:%d},,,{origin},ZZAB,"
        f"{day} 10:00:00+00:00,{day} 11:30:00+00:00,{stamp},"
        "48.1,16.5,300.0,50.9,4.5,-15.24\n"
    )


def _days(month: str) -> list[dt.date]:
    return [day for day in opensky.month_days(month) if day != GAP_DAY]


def _body(month: str) -> str:
    days = _days(month)
    # The first flight of every month has no origin.
    return _line(days[0], origin="") + "".join(_line(day) for day in days[1:])


def _file_name(month: str) -> str:
    days = _days(month)
    return config.flights_file_name(days[0], days[-1])


def _write_file(folder: Path, month: str, body: str | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / _file_name(month)
    text = schemas.FLIGHTS.header + "\n" + (_body(month) if body is None else body)
    path.write_bytes(gzip.compress(text.encode(), mtime=0))
    return path


def _describe(paths: config.TierPaths, path: Path, rows: bool) -> manifest.LockEntry:
    return manifest.describe(
        path,
        data_root=paths.data_root,
        source=schemas.FLIGHTS.name,
        url=f"synthetic://{path.name}",
        hashed=manifest.HASHED_FILE,
        algorithm="md5",
        rows=rows,
    )


def _write_world(paths: config.TierPaths, rows: bool = True) -> None:
    files = [_write_file(paths.raw_flights, month) for month in opensky.months()]
    manifest.write_lock(
        paths.sources_lock,
        {path.name: _describe(paths, path, rows) for path in files},
    )


def _write_gaps(root: Path, body: str = GAP_ROW) -> None:
    seed = root / config.DBT_PROJECT_DIR / opensky.GAPS_SEED
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_text(GAPS_HEADER + body, encoding="utf-8", newline="\n")


def _rewrite(paths: config.TierPaths, month: str, body: str) -> None:
    """Replace one month file and its lock entry (rows left open)."""
    path = _write_file(paths.raw_flights, month, body)
    lock = manifest.read_lock(paths.sources_lock)
    lock[path.name] = _describe(paths, path, rows=False)
    manifest.write_lock(paths.sources_lock, lock)


def _manifest(paths: config.TierPaths) -> dict[str, dict[str, dict[str, object]]]:
    payload = json.loads(paths.manifest.read_text(encoding="utf-8"))
    return {
        kind: {item["name"]: item for item in payload[kind]}
        for kind in ("files", "bronze")
    }


@pytest.fixture
def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> config.TierPaths:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    paths = config.paths("demo")
    _write_world(paths)
    _write_gaps(tmp_path)
    return paths


def test_first_run_converts_every_month_to_nine_typed_columns(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert opensky.run("demo", None, False) == 0
    out = capsys.readouterr().out
    assert "demo: 48 of 48 flight months verified;" in out
    assert "hashed 48, accepted from the manifest 0, downloaded 0" in out
    assert "bronze converted 48, current 0" in out
    assert "flights 2021-05: 30 rows, 30 days" in out

    january = demo.bronze_flights_month("2019-01")
    assert len(list(demo.bronze_flights.glob("month=*/flights.parquet"))) == 48
    assert not list(demo.bronze_flights.glob("month=*/*.tmp"))
    with config.connect() as connection:
        relation = connection.sql(
            f"select * from read_parquet('{january.as_posix()}', "
            "hive_partitioning = false)"
        )
        assert tuple(relation.columns) == schemas.FLIGHTS_BRONZE_COLUMNS
        assert [str(dtype) for dtype in relation.types] == [
            *["VARCHAR"] * 4,
            *["TIMESTAMP WITH TIME ZONE"] * 3,
            *["DOUBLE"] * 2,
        ]
        # An empty field is NULL in bronze, never an empty string.
        assert connection.execute(
            "select count(*), count(origin), count(*) filter (where origin = ''), "
            "min(cast(day as date)), max(cast(lastseen as date)), min(altitude_2) "
            f"from read_parquet('{january.as_posix()}')"
        ).fetchall() == [(31, 30, 0, dt.date(2019, 1, 1), dt.date(2019, 1, 31), -15.24)]

    record = _manifest(demo)
    may = record["files"][_file_name("2021-05")]
    assert (may["month"], may["rows"], may["distinct_days"]) == ("2021-05", 30, 30)
    assert str(may["checksum"]).startswith("md5:")
    assert may["schema_hash"] == manifest.schema_hash(schemas.FLIGHTS)
    bronze = record["bronze"]["flights_2021-05"]
    assert bronze["path"] == "bronze/flights/month=2021-05/flights.parquet"
    assert bronze["columns"] == list(schemas.FLIGHTS_BRONZE_COLUMNS)
    assert bronze["gap_days"] == [str(GAP_DAY)]
    assert record["bronze"]["flights_2021-06"]["gap_days"] == []
    assert sum(int(str(item["rows"])) for item in record["files"].values()) == 1460


def test_rerun_converts_nothing_and_verify_hashes_again(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert opensky.run("demo", None, False) == 0
    before = demo.manifest.read_bytes()
    stamps = {
        path: path.stat().st_mtime_ns for path in demo.bronze_flights.rglob("*.parquet")
    }
    capsys.readouterr()

    assert opensky.run("demo", None, False) == 0
    out = capsys.readouterr().out
    assert "hashed 0, accepted from the manifest 48, downloaded 0" in out
    assert "bronze converted 0, current 48" in out
    assert demo.manifest.read_bytes() == before

    assert opensky.run("demo", None, True) == 0
    out = capsys.readouterr().out
    assert "hashed 48, accepted from the manifest 0, downloaded 0" in out
    assert "bronze converted 0, current 48" in out
    assert stamps == {
        path: path.stat().st_mtime_ns for path in demo.bronze_flights.rglob("*.parquet")
    }


def test_only_converts_one_month_and_refuses_an_unknown_one(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert opensky.run("demo", "2020-04", False) == 0
    assert "1 of 1 flight months verified (--only 2020-04)" in capsys.readouterr().out
    assert [path.parent.name for path in demo.bronze_flights.rglob("*.parquet")] == [
        "month=2020-04"
    ]
    assert opensky.run("demo", "2023-01", False) == 1
    assert "--only 2023-01" in capsys.readouterr().err


def test_deleted_bronze_month_is_rebuilt_alone(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert opensky.run("demo", None, False) == 0
    demo.bronze_flights_month("2022-08").unlink()
    capsys.readouterr()
    assert opensky.run("demo", None, False) == 0
    out = capsys.readouterr().out
    assert "accepted from the manifest 48" in out
    assert "bronze converted 1, current 47" in out
    assert demo.bronze_flights_month("2022-08").is_file()


def test_verify_rebuilds_a_bronze_file_that_differs_from_its_record(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert opensky.run("demo", None, False) == 0
    shutil.copyfile(
        demo.bronze_flights_month("2019-02"), demo.bronze_flights_month("2019-01")
    )
    capsys.readouterr()
    assert opensky.run("demo", None, True) == 0
    assert "bronze converted 1, current 47" in capsys.readouterr().out


def test_changed_gap_seed_validates_the_month_again(
    demo: config.TierPaths, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert opensky.run("demo", None, False) == 0
    capsys.readouterr()
    # A new gap row for a day that holds rows: the accepted bronze file of that
    # month is no longer current, and the conversion refuses the seed.
    _write_gaps(tmp_path, GAP_ROW + f"{schemas.FLIGHTS.name},2020-02-29,invented\n")
    assert opensky.run("demo", None, False) == 1
    captured = capsys.readouterr()
    assert "listed as a gap that hold rows: ['2020-02-29']" in captured.err
    assert "47 of 48 flight months verified" in captured.out
    assert "bronze converted 0, current 47" in captured.out


def test_rows_enter_the_lock_once_and_must_be_reproduced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    paths = config.paths("demo")
    _write_world(paths, rows=False)
    _write_gaps(tmp_path)
    name = _file_name("2019-01")
    assert manifest.read_lock(paths.sources_lock)[name].rows is None

    assert opensky.run("demo", "2019-01", False) == 0
    lock = manifest.read_lock(paths.sources_lock)
    assert lock[name].rows == 31
    assert lock[_file_name("2019-02")].rows is None

    lock[name] = manifest.LockEntry(**{**lock[name].__dict__, "rows": 5})
    manifest.write_lock(paths.sources_lock, lock)
    before = paths.bronze_flights_month("2019-01").read_bytes()
    capsys.readouterr()
    assert opensky.run("demo", "2019-01", False) == 1
    assert "read 31 rows, the lock says 5" in capsys.readouterr().err
    assert paths.bronze_flights_month("2019-01").read_bytes() == before
    assert not list(paths.bronze_flights.rglob("*.tmp"))


def test_changed_file_fails_and_the_other_months_still_verify(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    path = demo.raw_flights / _file_name("2020-06")
    path.write_bytes(
        gzip.compress(
            (schemas.FLIGHTS.header + "\n" + _body("2020-06")).encode() + b"\n", mtime=0
        )
    )
    assert opensky.run("demo", None, False) == 1
    captured = capsys.readouterr()
    assert "flights 2020-06:" in captured.err
    assert "the lock says" in captured.err
    assert "['2020-06']" in captured.err
    assert "47 of 48 flight months verified" in captured.out
    assert not demo.bronze_flights_month("2020-06").exists()


def test_missing_month_and_missing_file_give_a_non_zero_exit(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    (demo.raw_flights / _file_name("2019-03")).unlink()
    assert opensky.run("demo", None, False) == 1
    captured = capsys.readouterr()
    assert "file is missing" in captured.err
    assert "47 of 48 flight months verified" in captured.out

    lock = manifest.read_lock(demo.sources_lock)
    del lock[_file_name("2019-03")]
    manifest.write_lock(demo.sources_lock, lock)
    assert opensky.run("demo", None, False) == 1
    assert (
        "47 flight months listed, expected 48 (missing ['2019-03']"
        in capsys.readouterr().err
    )


def test_file_that_is_not_in_the_lock_is_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copyfile(
        demo.raw_flights / _file_name("2019-01"),
        demo.raw_flights / "flightlist_20230101_20230131.csv.gz",
    )
    assert opensky.run("demo", None, False) == 1
    assert "not in sources.lock.json" in capsys.readouterr().err
    assert not demo.bronze_flights.exists()


def test_day_outside_the_file_month_is_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    stray = _line(dt.date(2019, 1, 31), arrival_day=dt.date(2019, 2, 1))
    _rewrite(demo, "2019-01", _body("2019-01") + stray)
    assert opensky.run("demo", "2019-01", False) == 1
    assert "day missing or outside 2019-01: 1 rows" in capsys.readouterr().err
    assert not list(demo.bronze_flights.rglob("*.parquet*"))


def test_day_without_rows_fails_unless_it_is_a_listed_gap(
    demo: config.TierPaths, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = [day for day in _days("2019-06") if day.day != 14]
    _rewrite(demo, "2019-06", "".join(_line(day) for day in kept))
    assert opensky.run("demo", "2019-06", False) == 1
    assert "29 distinct days, expected 30" in (err := capsys.readouterr().err)
    assert "2019-06-14" in err

    # The same file passes once the day is a known gap of this source, and a
    # gap listed for another source excuses nothing.
    _write_gaps(tmp_path, GAP_ROW + "iem_metar,2019-06-14,another source\n")
    assert opensky.run("demo", "2019-06", False) == 1
    _write_gaps(tmp_path, GAP_ROW + f"{schemas.FLIGHTS.name},2019-06-14,invented\n")
    assert opensky.run("demo", "2019-06", False) == 0
    assert _manifest(demo)["files"][_file_name("2019-06")]["distinct_days"] == 29
    capsys.readouterr()

    # A day listed as a gap that holds rows is a wrong seed: refused as well.
    _write_gaps(tmp_path, GAP_ROW + f"{schemas.FLIGHTS.name},2019-07-04,invented\n")
    assert opensky.run("demo", "2019-07", False) == 1
    assert "listed as a gap that hold rows: ['2019-07-04']" in capsys.readouterr().err


def test_header_and_type_drift_are_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    path = demo.raw_flights / _file_name("2019-01")
    text = schemas.FLIGHTS.header.replace("icao24", "icao") + "\n" + _body("2019-01")
    path.write_bytes(gzip.compress(text.encode(), mtime=0))
    lock = manifest.read_lock(demo.sources_lock)
    lock[path.name] = _describe(demo, path, rows=False)
    manifest.write_lock(demo.sources_lock, lock)
    assert opensky.run("demo", "2019-01", False) == 1
    assert "header does not match" in capsys.readouterr().err

    body = _body("2019-02").replace("-15.24", "low", 1)
    _rewrite(demo, "2019-02", body)
    assert opensky.run("demo", "2019-02", False) == 1
    err = capsys.readouterr().err
    assert "flights 2019-02:" in err
    # The reader's message quotes the source line; only its first line is shown.
    assert "TST" not in err
    assert not list(demo.bronze_flights.rglob("*.parquet*"))


def test_demo_tier_without_flight_entries_never_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the demo tier must not download")

    monkeypatch.setattr(opensky.fetch, "fetch", no_network)
    assert opensky.run("demo", None, False) == 1
    assert "headwind synth" in capsys.readouterr().err


def _record(folder: Path) -> dict[str, object]:
    """A record listing in the shape of the Zenodo API, for the files in a folder."""
    files: list[dict[str, object]] = [
        {"key": "LICENSE.txt", "size": 10, "checksum": "md5:" + "0" * 32},
        {"key": "readme.md", "size": 10, "checksum": "md5:" + "1" * 32},
    ]
    for path in sorted(folder.iterdir()):
        found = manifest.digest(path)
        files.append(
            {"key": path.name, "size": found.bytes, "checksum": f"md5:{found.md5}"}
        )
    return {"id": opensky.RECORD_ID, "files": files}


def test_entries_from_record_keep_the_publisher_md5_and_skip_other_files(
    tmp_path: Path,
) -> None:
    path = _write_file(tmp_path / "served", "2021-05")
    entries = opensky.entries_from_record(_record(tmp_path / "served"), "2026-12-24")
    assert list(entries) == ["flightlist_20210501_20210530.csv.gz"]
    entry = entries[path.name]
    assert entry.md5 == manifest.digest(path).md5
    assert entry.sha256 is None and entry.rows is None
    assert entry.bytes == path.stat().st_size
    assert entry.hashed == manifest.HASHED_FILE
    assert entry.path == f"raw/flights/{path.name}"
    assert entry.url == (
        f"https://zenodo.org/api/records/7923702/files/{path.name}/content"
    )
    with pytest.raises(manifest.VerificationError, match="no md5"):
        opensky.entries_from_record(
            {"files": [{"key": path.name, "size": 1, "checksum": "sha1:abc"}]}, "x"
        )


def test_first_pull_adopts_local_files_by_md5_and_downloads_an_absent_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    _write_gaps(tmp_path)
    paths = config.paths("full")
    served = tmp_path / "served"
    for month in opensky.months():
        _write_file(served, month)
    shutil.copytree(served, paths.raw_flights)
    absent = paths.raw_flights / _file_name("2022-12")
    absent.unlink()
    requested: list[tuple[str, str | None]] = []

    def download(url: str, dest: Path, *, md5: str | None = None, **_: object) -> None:
        requested.append((url, md5))
        shutil.copyfile(served / dest.name, dest)

    monkeypatch.setattr(opensky, "read_record", lambda: _record(served))
    monkeypatch.setattr(opensky.fetch, "fetch", download)

    assert opensky.run("full", None, False) == 0
    out = capsys.readouterr().out
    assert "reading the file list of Zenodo record 7923702" in out
    assert "48 of 48 flight months verified; hashed 48" in out
    assert "downloaded 1; bronze converted 48, current 0" in out
    assert requested == [
        (opensky.file_url(absent.name), manifest.digest(served / absent.name).md5)
    ]
    lock = manifest.read_lock(paths.sources_lock)
    assert len(lock) == 48
    assert {entry.rows for entry in lock.values()} == {28, 29, 30, 31}
    assert all(entry.md5 and entry.retrieved for entry in lock.values())

    # With the lock in place the record is never read again.
    monkeypatch.setattr(opensky, "read_record", lambda: pytest.fail("record read"))
    lock_bytes = paths.sources_lock.read_bytes()
    assert opensky.run("full", None, True) == 0
    assert "downloaded 0; bronze converted 0, current 48" in capsys.readouterr().out
    assert paths.sources_lock.read_bytes() == lock_bytes


def test_local_file_that_differs_from_the_record_is_not_adopted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    _write_gaps(tmp_path)
    paths = config.paths("full")
    served = tmp_path / "served"
    for month in opensky.months():
        _write_file(served, month)
    shutil.copytree(served, paths.raw_flights)
    month = "2019-01"
    _write_file(paths.raw_flights, month, _body(month).replace("ZZAB", "ZZAC"))
    monkeypatch.setattr(opensky, "read_record", lambda: _record(served))

    assert opensky.run("full", month, False) == 1
    assert "the lock says" in capsys.readouterr().err
    assert not paths.bronze_flights.exists()
    assert manifest.read_lock(paths.sources_lock)[_file_name(month)].rows is None


def test_record_that_lacks_a_month_is_refused_before_the_lock_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    _write_gaps(tmp_path)
    served = tmp_path / "served"
    for month in opensky.months()[:-1]:
        _write_file(served, month)
    monkeypatch.setattr(opensky, "read_record", lambda: _record(served))
    assert opensky.run("full", None, False) == 1
    assert "expected 48 (missing ['2022-12']" in capsys.readouterr().err
    assert not config.paths("full").sources_lock.exists()


def test_file_month_reads_the_name_and_refuses_other_shapes() -> None:
    assert opensky.file_month("flightlist_20210501_20210530.csv.gz") == "2021-05"
    assert opensky.file_month("flightlist_20200201_20200229.csv.gz") == "2020-02"
    for name in (
        "flightlist_20190102_20190131.csv.gz",
        "flightlist_20190101_20190228.csv.gz",
        "flightlist_20190201_20190231.csv.gz",
        "flights_2019-01.csv.gz",
    ):
        with pytest.raises(manifest.IngestError):
            opensky.file_month(name)


def test_months_and_days_cover_the_study_period() -> None:
    months = opensky.months()
    assert (len(months), months[0], months[-1]) == (48, "2019-01", "2022-12")
    assert len(opensky.month_days("2020-02")) == 29
    assert sum(len(opensky.month_days(month)) for month in months) == 1461


def test_count_records_ignores_the_header_and_a_missing_final_line_break(
    tmp_path: Path,
) -> None:
    for name, content, expected in (
        ("a.csv.gz", b"h\n1\n2\n", 2),
        ("b.csv.gz", b"h\n1\n2", 2),
        ("c.csv.gz", b"h\n", 0),
        ("d.csv.gz", b"", 0),
    ):
        path = tmp_path / name
        path.write_bytes(gzip.compress(content, mtime=0))
        assert opensky.count_records(path) == expected


def test_known_gaps_reads_only_the_flight_rows_of_the_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    with pytest.raises(manifest.IngestError, match="seed is missing"):
        opensky.known_gaps()
    _write_gaps(tmp_path, GAP_ROW + "iem_metar,2020-01-01,another source\n")
    assert opensky.known_gaps() == frozenset({GAP_DAY})


def test_the_committed_seed_lists_the_three_days_the_publisher_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HEADWIND_ROOT", raising=False)
    assert opensky.known_gaps() == frozenset(
        {dt.date(2021, 3, 14), dt.date(2021, 5, 31), dt.date(2021, 11, 23)}
    )
