"""The downloader against a local HTTP server: resume, checksums, retries.

The server runs in a thread on a loopback port and follows a script, one
behaviour per request. No test touches the network.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from headwind.ingest import fetch

PAYLOAD = bytes(range(256)) * 40  # 10,240 bytes, every offset distinguishable
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()
MD5 = hashlib.md5(PAYLOAD).hexdigest()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        state: dict[str, Any] = self.server.state  # type: ignore[attr-defined]
        state["ranges"].append(self.headers.get("Range"))
        state["encodings"].append(self.headers.get("Accept-Encoding"))
        script: list[str] = state["script"]
        behaviour = script.pop(0) if script else "ok"
        payload: bytes = state["payload"]

        if behaviour.startswith("status:"):
            parts = behaviour.split(":")
            self.send_response(int(parts[1]))
            if len(parts) > 2:
                self.send_header("Retry-After", parts[2])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if behaviour.startswith("cut:"):
            # Announce the whole body, send only the first bytes, drop the line.
            sent = int(behaviour.split(":")[1])
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload[:sent])
            self.wfile.flush()
            self.close_connection = True
            return
        requested = self.headers.get("Range")
        if requested and behaviour != "ignore_range":
            start = int(requested.removeprefix("bytes=").rstrip("-"))
            if start >= len(payload):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(payload)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = payload[start:]
            self.send_response(206)
            self.send_header(
                "Content-Range", f"bytes {start}-{len(payload) - 1}/{len(payload)}"
            )
        else:
            body = payload
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    # Small chunks, so a cut body leaves several whole chunks on disk.
    monkeypatch.setattr(fetch, "CHUNK", 256)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    state: dict[str, Any] = {
        "payload": PAYLOAD,
        "script": [],
        "ranges": [],
        "encodings": [],
        "url": f"http://127.0.0.1:{httpd.server_address[1]}/file.csv",
    }
    httpd.state = state  # type: ignore[attr-defined]
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    try:
        yield state
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _fetch(
    server: dict[str, Any], dest: Path, **kwargs: Any
) -> tuple[Any, list[float]]:
    sleeps: list[float] = []
    kwargs.setdefault("rng", lambda: 1.0)
    result = fetch.fetch(server["url"], dest, sleep=sleeps.append, **kwargs)
    return result, sleeps


def test_download_hashes_while_streaming_and_leaves_no_part(
    server: dict[str, Any], tmp_path: Path
) -> None:
    dest = tmp_path / "file.csv"
    result, sleeps = _fetch(server, dest, sha256=SHA256, md5=MD5)
    assert dest.read_bytes() == PAYLOAD
    assert (result.bytes, result.sha256, result.md5) == (len(PAYLOAD), SHA256, MD5)
    assert result.attempts == 1 and sleeps == []
    assert not dest.with_name("file.csv.part").exists()
    # Byte offsets only mean something on unencoded transfers.
    assert server["encodings"] == ["identity"]
    assert server["ranges"] == [None]


def test_truncated_body_is_resumed_with_a_range_request(
    server: dict[str, Any], tmp_path: Path
) -> None:
    server["script"] = ["cut:4096", "ok"]
    dest = tmp_path / "file.csv"
    result, sleeps = _fetch(server, dest, sha256=SHA256)
    assert dest.read_bytes() == PAYLOAD
    assert result.attempts == 2 and len(sleeps) == 1
    first, second = server["ranges"]
    assert first is None and second is not None
    offset = int(second.removeprefix("bytes=").rstrip("-"))
    assert 0 < offset <= 4096


def test_part_left_by_a_killed_run_is_resumed(
    server: dict[str, Any], tmp_path: Path
) -> None:
    dest = tmp_path / "file.csv"
    dest.with_name("file.csv.part").write_bytes(PAYLOAD[:3000])
    result, _ = _fetch(server, dest, sha256=SHA256)
    assert server["ranges"] == ["bytes=3000-"]
    assert dest.read_bytes() == PAYLOAD and result.sha256 == SHA256


def test_server_that_ignores_range_restarts_the_file(
    server: dict[str, Any], tmp_path: Path
) -> None:
    server["script"] = ["ignore_range"]
    dest = tmp_path / "file.csv"
    dest.with_name("file.csv.part").write_bytes(b"stale bytes from another file")
    result, _ = _fetch(server, dest, sha256=SHA256)
    assert dest.read_bytes() == PAYLOAD and result.bytes == len(PAYLOAD)


def test_part_longer_than_the_remote_file_restarts(
    server: dict[str, Any], tmp_path: Path
) -> None:
    dest = tmp_path / "file.csv"
    dest.with_name("file.csv.part").write_bytes(PAYLOAD + b"extra")
    result, sleeps = _fetch(server, dest, sha256=SHA256)
    assert server["ranges"] == [f"bytes={len(PAYLOAD) + 5}-", None]
    assert dest.read_bytes() == PAYLOAD and result.attempts == 2
    assert len(sleeps) == 1


def test_checksum_mismatch_is_never_accepted(
    server: dict[str, Any], tmp_path: Path
) -> None:
    dest = tmp_path / "file.csv"
    with pytest.raises(fetch.ChecksumError, match="expected sha256"):
        _fetch(server, dest, sha256="0" * 64)
    with pytest.raises(fetch.ChecksumError, match="expected md5"):
        _fetch(server, dest, md5="0" * 32)
    assert not dest.exists()
    assert not dest.with_name("file.csv.part").exists()
    # A stale part that splices into a wrong file fails the same way, and the
    # next run starts clean.
    dest.with_name("file.csv.part").write_bytes(b"x" * 3000)
    with pytest.raises(fetch.ChecksumError):
        _fetch(server, dest, sha256=SHA256)
    assert not dest.exists() and not dest.with_name("file.csv.part").exists()
    result, _ = _fetch(server, dest, sha256=SHA256)
    assert result.sha256 == SHA256


def test_429_waits_for_retry_after(server: dict[str, Any], tmp_path: Path) -> None:
    server["script"] = ["status:429:7", "ok"]
    dest = tmp_path / "file.csv"
    result, sleeps = _fetch(server, dest, sha256=SHA256)
    assert sleeps == [7.0]
    assert result.attempts == 2 and dest.read_bytes() == PAYLOAD


def test_5xx_backs_off_exponentially_then_gives_up(
    server: dict[str, Any], tmp_path: Path
) -> None:
    server["script"] = ["status:503"] * 4
    dest = tmp_path / "file.csv"
    with pytest.raises(fetch.FetchError, match="gave up after 4 attempts"):
        _fetch(server, dest, max_attempts=4)
    assert not dest.exists()
    assert len(server["ranges"]) == 4


def test_backoff_grows_and_is_capped(server: dict[str, Any], tmp_path: Path) -> None:
    server["script"] = ["status:500", "status:502", "status:503", "status:504", "ok"]
    _, sleeps = _fetch(server, tmp_path / "file.csv", max_delay=5.0)
    assert sleeps == [1.0, 2.0, 4.0, 5.0]


def test_permanent_client_error_fails_at_once(
    server: dict[str, Any], tmp_path: Path
) -> None:
    server["script"] = ["status:404"]
    dest = tmp_path / "file.csv"
    with pytest.raises(fetch.FetchError, match="HTTP 404"):
        _fetch(server, dest)
    assert len(server["ranges"]) == 1 and not dest.exists()


def test_partial_file_is_never_visible_under_the_final_name(
    server: dict[str, Any], tmp_path: Path
) -> None:
    server["script"] = ["cut:2048", "cut:2048", "cut:2048"]
    dest = tmp_path / "file.csv"
    with pytest.raises(fetch.FetchError, match="gave up after 3 attempts"):
        _fetch(server, dest, max_attempts=3, sha256=SHA256)
    assert not dest.exists()
    part = dest.with_name("file.csv.part")
    # What arrived is kept for the next run, and it is a prefix of the file.
    assert not part.exists() or PAYLOAD.startswith(part.read_bytes())


def test_connection_refused_is_retried(tmp_path: Path) -> None:
    sleeps: list[float] = []
    with pytest.raises(fetch.FetchError, match="gave up after 2 attempts"):
        fetch.fetch(
            "http://127.0.0.1:9/none.csv",
            tmp_path / "none.csv",
            max_attempts=2,
            timeout=(2.0, 2.0),
            sleep=sleeps.append,
        )
    assert len(sleeps) == 1


def test_retry_after_header_forms() -> None:
    assert fetch.parse_retry_after("12") == 12.0
    assert fetch.parse_retry_after(None) is None
    assert fetch.parse_retry_after("soon") is None
    now = dt.datetime(2026, 12, 24, 12, 0, 0, tzinfo=dt.UTC)
    assert fetch.parse_retry_after("Thu, 24 Dec 2026 12:00:30 GMT", now) == 30.0
    assert fetch.parse_retry_after("Thu, 24 Dec 2026 11:00:00 GMT", now) == 0.0


def test_backoff_has_jitter_and_respects_the_server() -> None:
    low = fetch.backoff_seconds(3, rng=lambda: 0.0)
    high = fetch.backoff_seconds(3, rng=lambda: 1.0)
    assert (low, high) == (2.0, 4.0)
    assert fetch.backoff_seconds(1, retry_after=20.0, rng=lambda: 0.0) == 20.0
    assert fetch.backoff_seconds(1, retry_after=9999.0) == fetch.MAX_RETRY_AFTER
    assert fetch.backoff_seconds(20, max_delay=60.0, rng=lambda: 1.0) == 60.0


def test_gzip_file_is_deterministic_and_carries_no_name_or_time(
    tmp_path: Path,
) -> None:
    source = tmp_path / "named.csv"
    source.write_bytes(PAYLOAD)
    fetch.gzip_file(source, tmp_path / "a.csv.gz")
    fetch.gzip_file(source, tmp_path / "b.csv.gz")
    packed = (tmp_path / "a.csv.gz").read_bytes()
    assert packed == (tmp_path / "b.csv.gz").read_bytes()
    assert gzip.decompress(packed) == PAYLOAD
    assert packed[3] == 0  # no FNAME flag
    assert packed[4:8] == b"\x00\x00\x00\x00"  # mtime 0
    assert b"named" not in packed
    assert not (tmp_path / "a.csv.gz.tmp").exists()


def test_fetch_gzipped_stores_the_downloaded_bytes_compressed(
    server: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    dest = tmp_path / "reference" / "file.csv.gz"
    dest.parent.mkdir()
    seen: list[bytes] = []
    result = fetch.fetch_gzipped(
        server["url"], dest, sha256=SHA256, check=lambda p: seen.append(p.read_bytes())
    )
    assert seen == [PAYLOAD]
    assert gzip.decompress(dest.read_bytes()) == PAYLOAD
    # Size and checksum describe the content, which is what the lock records.
    assert (result.bytes, result.sha256) == (len(PAYLOAD), SHA256)
    assert list((tmp_path / "data" / "tmp" / "fetch").iterdir()) == []


def test_fetch_gzipped_rejects_a_file_that_fails_its_check(
    server: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    dest = tmp_path / "file.csv.gz"

    def refuse(path: Path) -> None:
        raise ValueError("header does not match")

    with pytest.raises(ValueError, match="header"):
        fetch.fetch_gzipped(server["url"], dest, check=refuse)
    assert not dest.exists()
    assert list((tmp_path / "data" / "tmp" / "fetch").iterdir()) == []
    with pytest.raises(ValueError, match=r"\.gz"):
        fetch.fetch_gzipped(server["url"], tmp_path / "file.csv")
