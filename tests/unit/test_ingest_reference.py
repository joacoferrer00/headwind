"""Reference ingest end to end on a tiny invented world: verify, convert, rerun.

The world is written under a temporary root as the demo tier, with a lock built
by ``manifest.describe``. No row comes from a real source and nothing is
downloaded.
"""

from __future__ import annotations

import bz2
import functools
import gzip
import hashlib
import json
import threading
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from headwind import config, ingest, schemas
from headwind.ingest import eurocontrol, manifest, ourairports

BLANK_DELAY = "," * 19  # 18 delay columns and two counts left empty

TRAFFIC = {
    2019: "2019,01,JAN,2019-01-01,ZZAA,Alpha,Austria,10,12,22,,,\n"
    "2019,12,DEC,2019-12-31,ZZAB,Beta,Belgium,5,6,11,5,6,11\n",
    2020: "2020,02,FEB,2020-02-29,ZZAA,Alpha,Austria,9,9,18,,,\n",
}
DELAY = {
    2019: f"2019,1,JAN,2019-01-01T00:00:00Z,ZZAA,Alpha,Austria,12{BLANK_DELAY},v2\n"
    "2019,1,JAN,2019-01-02T00:00:00Z,ZZAA,Alpha,Austria,11,30,0,0,0,0,0,0,0,0,0,0,0,"
    "0,0,0,30,0,3,1,v2\n",
}
METAR = {
    "ZZAA": "ZZAA,2019-01-01 00:20,6.21,M,M,4.00\n"
    "ZZAA,2019-01-01 00:50,0.93,-SN BR,31.00,22.00\n"
    "ZZAA,2022-12-31 23:50,M,M,M,M\n",
    "ZZAB": "ZZAB,2020-07-15 12:00,3.11,TS,M,8.00\n",
}
AIRPORTS = (
    '1,"ZZAA","large_airport","Alpha, International",48.1,16.5,600,'
    '"EU","AT","AT-9","Alpha","yes","ZZAA","ZAA",,,,,\n'
    '2,"ZZAB","large_airport","Beta",50.9,4.5,184,'
    '"EU","BE","BE-BRU","Beta","yes","ZZAB","ZAB",,,,,\n'
)


def _gz(path: Path, spec: schemas.SourceSpec, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress((spec.header + "\n" + body).encode(), mtime=0))


def _write_world(paths: config.TierPaths) -> dict[str, manifest.LockEntry]:
    files: list[tuple[Path, schemas.SourceSpec, str]] = []
    for year, body in TRAFFIC.items():
        path = paths.eurocontrol / config.traffic_file_name(year)
        _gz(path, schemas.AIRPORT_TRAFFIC, body)
        files.append((path, schemas.AIRPORT_TRAFFIC, manifest.HASHED_UNCOMPRESSED))
    for year, body in DELAY.items():
        path = paths.eurocontrol / config.delay_file_name(year)
        path.write_bytes(
            bz2.compress((schemas.AIRPORT_DELAY.header + "\n" + body).encode())
        )
        files.append((path, schemas.AIRPORT_DELAY, manifest.HASHED_FILE))
    for icao, body in METAR.items():
        path = paths.metar / config.metar_file_name(icao)
        _gz(path, schemas.METAR, body)
        files.append((path, schemas.METAR, manifest.HASHED_UNCOMPRESSED))
    path = paths.ourairports / config.OURAIRPORTS_FILE
    _gz(path, schemas.OURAIRPORTS, AIRPORTS)
    files.append((path, schemas.OURAIRPORTS, manifest.HASHED_UNCOMPRESSED))
    lock = {
        path.name: manifest.describe(
            path,
            data_root=paths.data_root,
            source=spec.name,
            url=f"synthetic://{path.name}",
            hashed=hashed,
        )
        for path, spec, hashed in files
    }
    manifest.write_lock(paths.sources_lock, lock)
    return lock


@pytest.fixture
def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> config.TierPaths:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    paths = config.paths("demo")
    _write_world(paths)
    return paths


def _rows(
    path: Path, columns: str = "*", order: str = "1, 2"
) -> list[tuple[object, ...]]:
    with config.connect() as connection:
        return connection.execute(
            f"select {columns} from read_parquet('{path.as_posix()}') order by {order}"
        ).fetchall()


def _bronze(paths: config.TierPaths) -> list[Path]:
    return [
        paths.bronze_airport_traffic,
        paths.bronze_airport_delay,
        paths.bronze_metar,
        paths.bronze_airports,
    ]


def test_first_run_converts_the_four_sources_with_spec_columns(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ingest.ingest_reference("demo", verify=False) == 0
    out = capsys.readouterr().out
    assert "6 of 6 reference files verified" in out
    assert "2 airport_traffic, 1 airport_delay, 2 metar, 1 airports" in out
    assert "hashed 6, accepted from the manifest 0, downloaded 0" in out
    assert "bronze converted 4, current 0" in out

    with config.connect() as connection:
        for path, spec in zip(
            _bronze(demo),
            (
                schemas.AIRPORT_TRAFFIC,
                schemas.AIRPORT_DELAY,
                schemas.METAR,
                schemas.OURAIRPORTS,
            ),
            strict=True,
        ):
            relation = connection.sql(
                f"select * from read_parquet('{path.as_posix()}')"
            )
            assert tuple(relation.columns) == spec.names
            assert not path.with_name(path.name + ".tmp").exists()
    assert len(_rows(demo.bronze_airport_traffic)) == 3
    # An empty delay cell is NULL in bronze, and an explicit 0 stays 0.
    delay = _rows(
        demo.bronze_airport_delay,
        "FLT_DATE, FLT_ARR_1, DLY_APT_ARR_1, DLY_APT_ARR_A_1, DLY_APT_ARR_W_1",
    )
    assert delay == [
        ("2019-01-01T00:00:00Z", 12, None, None, None),
        ("2019-01-02T00:00:00Z", 11, 30, 0, 30),
    ]
    assert len(_rows(demo.bronze_metar)) == 4
    assert _rows(demo.bronze_airports, "ident, name, elevation_ft") == [
        ("ZZAA", "Alpha, International", 600.0),
        ("ZZAB", "Beta", 184.0),
    ]
    # The decompressed delay file does not stay behind.
    assert not list((demo.data_root.parents[1] / "data" / "tmp").rglob("*.csv"))

    saved = json.loads(demo.manifest.read_text(encoding="utf-8"))
    assert [item["name"] for item in saved["bronze"]] == [
        "airport_delay",
        "airport_traffic",
        "airports",
        "metar",
    ]
    assert {item["name"]: item["rows"] for item in saved["bronze"]} == {
        "airport_delay": 2,
        "airport_traffic": 3,
        "airports": 2,
        "metar": 4,
    }
    assert len(saved["files"]) == 6


def test_second_run_hashes_nothing_and_converts_nothing(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ingest.ingest_reference("demo", verify=False) == 0
    before = {path: path.stat().st_mtime_ns for path in _bronze(demo)}
    manifest_before = demo.manifest.read_bytes()
    capsys.readouterr()

    assert ingest.ingest_reference("demo", verify=False) == 0
    out = capsys.readouterr().out
    assert "hashed 0, accepted from the manifest 6" in out
    assert "bronze converted 0, current 4" in out
    assert {path: path.stat().st_mtime_ns for path in _bronze(demo)} == before
    assert demo.manifest.read_bytes() == manifest_before

    # --verify hashes every file again and still converts nothing.
    assert ingest.ingest_reference("demo", verify=True) == 0
    out = capsys.readouterr().out
    assert "hashed 6, accepted from the manifest 0" in out
    assert "bronze converted 0, current 4" in out
    assert {path: path.stat().st_mtime_ns for path in _bronze(demo)} == before


def test_a_deleted_bronze_file_is_rebuilt_alone(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ingest.ingest_reference("demo", verify=False) == 0
    demo.bronze_metar.unlink()
    capsys.readouterr()
    assert ingest.ingest_reference("demo", verify=False) == 0
    assert "bronze converted 1, current 3" in capsys.readouterr().out
    assert demo.bronze_metar.is_file()


def test_verify_rebuilds_a_bronze_file_that_was_replaced(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ingest.ingest_reference("demo", verify=False) == 0
    converted = demo.bronze_metar.read_bytes()
    # A shorter file under the same name. Without --verify the manifest record
    # is taken at its word; with it the size on disk is compared.
    demo.bronze_metar.write_bytes(converted[: len(converted) // 2])
    capsys.readouterr()
    assert ingest.ingest_reference("demo", verify=False) == 0
    assert "bronze converted 0, current 4" in capsys.readouterr().out
    assert ingest.ingest_reference("demo", verify=True) == 0
    assert "bronze converted 1, current 3" in capsys.readouterr().out
    # Rows are written in a fixed order, so the rebuilt file has the same bytes.
    assert demo.bronze_metar.read_bytes() == converted


def test_the_same_inputs_give_the_same_bytes_on_every_conversion(
    demo: config.TierPaths,
) -> None:
    # The sessions run on four threads without insertion order. Enough rows for
    # several threads to take part, from files whose order the scheduler decides.
    with config.connect() as connection:
        connection.execute(
            "create temporary table many as "
            + " union all ".join(
                f"select {part} as part, range as n, hash(range) % 97 as value "
                "from range(60000)"
                for part in range(5)
            )
        )
        seen = set()
        for attempt in range(4):
            output = demo.data_root / f"many_{attempt}.parquet"
            manifest.write_parquet(
                connection, "select value, part, n from many", output
            )
            seen.add(hashlib.sha256(output.read_bytes()).hexdigest())
    assert len(seen) == 1
    rows = _rows(demo.data_root / "many_0.parquet", "count(*), sum(n)")
    assert rows == [(300000, 5 * sum(range(60000)))]


def test_a_changed_converter_converts_its_file_again(
    demo: config.TierPaths,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert ingest.ingest_reference("demo", verify=False) == 0
    original = manifest.converter_hash

    def edited(source: str) -> str:
        return "edited" if source == schemas.METAR.name else original(source)

    monkeypatch.setattr(manifest, "converter_hash", edited)
    capsys.readouterr()
    assert ingest.ingest_reference("demo", verify=False) == 0
    assert "bronze converted 1, current 3" in capsys.readouterr().out


def test_changed_file_fails_with_a_non_zero_exit_and_keeps_bronze(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ingest.ingest_reference("demo", verify=False) == 0
    before = demo.bronze_airport_traffic.read_bytes()
    tampered = TRAFFIC[2019].replace(",10,12,22,", ",10,13,23,")
    _gz(
        demo.eurocontrol / config.traffic_file_name(2019),
        schemas.AIRPORT_TRAFFIC,
        tampered,
    )
    assert ingest.run("demo", None, False) == 1
    assert "sha256" in capsys.readouterr().err
    assert demo.bronze_airport_traffic.read_bytes() == before


def test_missing_and_unlisted_files_fail(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    stray = demo.metar / config.metar_file_name("ZZZZ")
    _gz(stray, schemas.METAR, "ZZZZ,2019-01-01 00:20,6.21,M,M,4.00\n")
    assert ingest.run("demo", None, False) == 1
    assert "not in sources.lock.json" in capsys.readouterr().err
    stray.unlink()
    (demo.metar / config.metar_file_name("ZZAB")).unlink()
    assert ingest.run("demo", None, False) == 1
    assert "file is missing" in capsys.readouterr().err
    assert not demo.bronze_metar.exists()


def test_demo_tier_without_a_lock_never_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the demo tier must not download")

    monkeypatch.setattr(ingest.fetch, "fetch", no_network)
    assert ingest.run("demo", None, False) == 1
    assert "headwind synth" in capsys.readouterr().err


def _relock(paths: config.TierPaths, name: str, **changes: object) -> None:
    lock = manifest.read_lock(paths.sources_lock)
    lock[name] = manifest.LockEntry(**{**lock[name].__dict__, **changes})  # type: ignore[arg-type]
    manifest.write_lock(paths.sources_lock, lock)


def test_row_count_that_differs_from_the_lock_stops_the_conversion(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    _relock(demo, config.traffic_file_name(2019), rows=5)
    assert ingest.run("demo", None, False) == 1
    assert "read 2 rows, the lock says 5" in capsys.readouterr().err
    assert not demo.bronze_airport_traffic.exists()


def _reingest_with(
    paths: config.TierPaths, path: Path, spec: schemas.SourceSpec, body: str
) -> int:
    """Replace one file and its lock entry, then run the reference ingest."""
    if path.suffix == ".bz2":
        path.write_bytes(bz2.compress((spec.header + "\n" + body).encode()))
        hashed = manifest.HASHED_FILE
    else:
        _gz(path, spec, body)
        hashed = manifest.HASHED_UNCOMPRESSED
    lock = manifest.read_lock(paths.sources_lock)
    lock[path.name] = manifest.describe(
        path,
        data_root=paths.data_root,
        source=spec.name,
        url=f"synthetic://{path.name}",
        hashed=hashed,
    )
    manifest.write_lock(paths.sources_lock, lock)
    return ingest.run("demo", None, False)


def test_traffic_row_outside_its_file_year_is_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    body = TRAFFIC[2020] + "2021,01,JAN,2021-01-01,ZZAA,Alpha,Austria,9,9,18,,,\n"
    path = demo.eurocontrol / config.traffic_file_name(2020)
    assert _reingest_with(demo, path, schemas.AIRPORT_TRAFFIC, body) == 1
    assert "outside its file year: 1 rows" in capsys.readouterr().err
    assert not demo.bronze_airport_traffic.exists()


def test_delay_date_that_does_not_parse_is_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    body = f"2019,1,JAN,01/01/2019,ZZAA,Alpha,Austria,12{BLANK_DELAY},v2\n"
    path = demo.eurocontrol / config.delay_file_name(2019)
    assert _reingest_with(demo, path, schemas.AIRPORT_DELAY, body) == 1
    assert "does not parse" in capsys.readouterr().err
    assert not demo.bronze_airport_delay.exists()


def test_type_drift_in_a_source_file_is_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    body = "2019,01,JAN,2019-01-01,ZZAA,Alpha,Austria,ten,12,22,,,\n"
    path = demo.eurocontrol / config.traffic_file_name(2019)
    assert _reingest_with(demo, path, schemas.AIRPORT_TRAFFIC, body) == 1
    assert "FAILED" in capsys.readouterr().err
    assert not demo.bronze_airport_traffic.exists()


def test_header_drift_is_refused_before_any_row_is_read(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    path = demo.ourairports / config.OURAIRPORTS_FILE
    renamed = schemas.OURAIRPORTS.header.replace("elevation_ft", "elevation_m")
    path.write_bytes(gzip.compress((renamed + "\n" + AIRPORTS).encode(), mtime=0))
    lock = manifest.read_lock(demo.sources_lock)
    lock[path.name] = manifest.describe(
        path,
        data_root=demo.data_root,
        source=schemas.OURAIRPORTS.name,
        url="synthetic://airports.csv.gz",
        hashed=manifest.HASHED_UNCOMPRESSED,
    )
    manifest.write_lock(demo.sources_lock, lock)
    assert ingest.run("demo", None, False) == 1
    assert "elevation_ft" in capsys.readouterr().err


def test_repeated_airport_ident_is_refused(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    body = AIRPORTS + AIRPORTS.splitlines(keepends=True)[0]
    path = demo.ourairports / config.OURAIRPORTS_FILE
    assert _reingest_with(demo, path, schemas.OURAIRPORTS, body) == 1
    assert "ident missing or repeated" in capsys.readouterr().err


def test_verify_prints_the_coverage_report(
    demo: config.TierPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    # This world has no flight files, so the flight part fails afterwards. The
    # reference part and its report run first whatever it returns.
    assert ingest.run("demo", None, True) == 1
    out = capsys.readouterr().out
    assert "coverage report (demo)" in out
    assert "Station-years under 90% of hours:" in out
    # ZZAB has a report in 2020 only, so its other three years are listed.
    lines = [line.split() for line in out.splitlines()]
    assert ["ZZAB", "2019", "0", "0.0000"] in lines
    assert ["ZZAB", "2020", "1", "8784", "0.0001"] in lines
    assert "TS present" in out and "VCTS ABSENT" in out and "-SN present" in out
    assert "total_blank: 2019: 1" in out and "total_positive: 2019: 1" in out


def test_planned_reference_is_the_35_files_of_the_real_data_root() -> None:
    planned = ingest.planned_reference()
    by_source: dict[str, int] = {}
    for item in planned:
        by_source[item.source] = by_source.get(item.source, 0) + 1
    assert by_source == {
        schemas.AIRPORT_TRAFFIC.name: 5,
        schemas.AIRPORT_DELAY.name: 4,
        schemas.METAR.name: 25,
        schemas.OURAIRPORTS.name: 1,
    }
    assert len({item.name for item in planned}) == 35
    assert all(item.path.startswith("reference/") for item in planned)
    urls = {item.name: item.url for item in planned}
    assert urls["airport_traffic_2018.csv.gz"] == eurocontrol.traffic_url(2018)
    assert urls["airport_traffic_2018.csv.gz"].endswith("/airport_traffic_2018.csv")
    assert urls["apt_dly_2022.csv.bz2"].endswith("/csv/apt_dly_2022.csv.bz2")
    assert ourairports.PINNED_COMMIT in urls["airports.csv.gz"]
    assert "master" not in urls["airports.csv.gz"]
    assert "main" not in urls["airports.csv.gz"]
    hashed = {item.name: item.hashed for item in planned}
    assert hashed["apt_dly_2019.csv.bz2"] == manifest.HASHED_FILE
    assert hashed["EGLL_2019_2022.csv.gz"] == manifest.HASHED_UNCOMPRESSED


# --- first pull and refetch on the real data root, against a local server ---


class _Upstream(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        self.server.requested.append(self.path)  # type: ignore[attr-defined]
        super().do_GET()


@pytest.fixture
def upstream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, list[str]]]:
    """A local server standing in for the four publishers, with the real data
    root redirected to a temporary folder and four planned files."""
    served = tmp_path / "upstream"
    served.mkdir()
    bodies = {
        "airport_traffic_2019.csv": (schemas.AIRPORT_TRAFFIC, TRAFFIC[2019], False),
        "apt_dly_2019.csv.bz2": (schemas.AIRPORT_DELAY, DELAY[2019], True),
        "ZZAA.csv": (schemas.METAR, METAR["ZZAA"], False),
        "airports.csv": (schemas.OURAIRPORTS, AIRPORTS, False),
    }
    for name, (spec, body, packed) in bodies.items():
        content = (spec.header + "\n" + body).encode()
        (served / name).write_bytes(bz2.compress(content) if packed else content)
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_Upstream, directory=str(served))
    )
    httpd.requested = []  # type: ignore[attr-defined]
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    planned = [
        manifest.Planned(
            name=stored,
            source=spec.name,
            path=f"reference/{folder}/{stored}",
            url=f"{base}/{name}",
            hashed=manifest.HASHED_FILE if packed else manifest.HASHED_UNCOMPRESSED,
        )
        for (name, (spec, _, packed)), (folder, stored) in zip(
            bodies.items(),
            (
                ("eurocontrol", config.traffic_file_name(2019)),
                ("eurocontrol", config.delay_file_name(2019)),
                ("metar", config.metar_file_name("ZZAA")),
                ("ourairports", config.OURAIRPORTS_FILE),
            ),
            strict=True,
        )
    ]
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path / "repo"))
    monkeypatch.setattr(ingest, "planned_reference", lambda: planned)
    monkeypatch.setattr(ingest.time, "sleep", lambda seconds: None)
    try:
        yield served, httpd.requested  # type: ignore[attr-defined]
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_first_pull_records_checksums_and_a_rerun_downloads_nothing(
    upstream: tuple[Path, list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    served, requested = upstream
    paths = config.paths("official")
    assert ingest.run("official", None, False) == 0
    assert "downloaded 4; bronze converted 4" in capsys.readouterr().out
    assert len(requested) == 4

    lock = manifest.read_lock(paths.sources_lock)
    assert len(lock) == 4
    traffic = lock[config.traffic_file_name(2019)]
    raw = (served / "airport_traffic_2019.csv").read_bytes()
    assert traffic.sha256 == hashlib.sha256(raw).hexdigest()
    assert (traffic.bytes, traffic.rows, traffic.hashed) == (
        len(raw),
        2,
        "uncompressed",
    )
    assert traffic.retrieved is not None and len(traffic.retrieved) == 10
    # Traffic is stored gzip-compressed and decompresses to the published bytes.
    assert gzip.decompress((paths.data_root / traffic.path).read_bytes()) == raw
    # The delay file is stored as downloaded.
    delay = lock[config.delay_file_name(2019)]
    packed = (served / "apt_dly_2019.csv.bz2").read_bytes()
    assert (paths.data_root / delay.path).read_bytes() == packed
    assert (delay.sha256, delay.hashed) == (hashlib.sha256(packed).hexdigest(), "file")
    assert not list((config.root() / "data" / "tmp" / "fetch").iterdir())

    lock_bytes = paths.sources_lock.read_bytes()
    assert ingest.run("official", None, True) == 0
    assert "downloaded 0; bronze converted 0, current 4" in capsys.readouterr().out
    assert len(requested) == 4
    assert paths.sources_lock.read_bytes() == lock_bytes


def test_republished_upstream_file_is_refused_and_the_lock_stays(
    upstream: tuple[Path, list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    served, requested = upstream
    paths = config.paths("official")
    assert ingest.run("official", None, False) == 0
    lock_bytes = paths.sources_lock.read_bytes()
    stored = paths.eurocontrol / config.traffic_file_name(2019)
    original = (served / "airport_traffic_2019.csv").read_bytes()
    capsys.readouterr()

    # The local copy is lost and the publisher now serves other numbers.
    stored.unlink()
    (served / "airport_traffic_2019.csv").write_bytes(
        original.replace(b",10,12,22,", b",10,13,23,")
    )
    assert ingest.run("official", None, False) == 1
    assert "expected sha256" in capsys.readouterr().err
    assert not stored.exists()
    assert paths.sources_lock.read_bytes() == lock_bytes

    # With the published bytes back, the file is fetched again and accepted.
    (served / "airport_traffic_2019.csv").write_bytes(original)
    assert ingest.run("official", None, False) == 0
    assert gzip.decompress(stored.read_bytes()) == original
    assert paths.sources_lock.read_bytes() == lock_bytes
    assert len(requested) == 6


def test_download_with_a_wrong_header_is_never_stored(
    upstream: tuple[Path, list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    served, _ = upstream
    (served / "ZZAA.csv").write_bytes(b"ERROR: too many requests\n")
    paths = config.paths("official")
    assert ingest.run("official", None, False) == 1
    assert "header does not match" in capsys.readouterr().err
    assert not (paths.metar / config.metar_file_name("ZZAA")).exists()
    assert config.metar_file_name("ZZAA") not in manifest.read_lock(paths.sources_lock)


def test_lock_entry_nobody_expects_is_refused(
    upstream: tuple[Path, list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    paths = config.paths("official")
    assert ingest.run("official", None, False) == 0
    lock = manifest.read_lock(paths.sources_lock)
    entry = lock[config.metar_file_name("ZZAA")]
    lock["ZZZZ_2019_2022.csv.gz"] = manifest.LockEntry(
        **{**entry.__dict__, "name": "ZZZZ_2019_2022.csv.gz"}
    )
    manifest.write_lock(paths.sources_lock, lock)
    capsys.readouterr()
    assert ingest.run("official", None, False) == 1
    assert "nobody expects" in capsys.readouterr().err
