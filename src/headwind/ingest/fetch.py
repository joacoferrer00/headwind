"""One downloader for every source.

``fetch`` streams a URL to ``<name>.part``, resumes an interrupted download with
an HTTP Range request, hashes while it streams, compares the result with the
expected checksum and only then moves the file into place. A file that failed
its checksum or stopped half way is never visible under its final name.

Retries use exponential backoff with jitter on 408, 425, 429, every 5xx answer
and on connection, timeout and truncated-body errors. A ``Retry-After`` header
is honoured. Any other 4xx answer is permanent and fails at once.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import gzip
import hashlib
import os
import random
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import requests

from headwind import config

CHUNK: Final = 1 << 20
USER_AGENT: Final = "headwind-ingest/2.0 (python-requests)"
RETRY_STATUS: Final = frozenset({408, 425, 429})
MAX_RETRY_AFTER: Final = 300.0
_CONTENT_RANGE: Final = re.compile(r"^bytes (\d+)-(\d+)/(\d+|\*)$")


class FetchError(RuntimeError):
    """A download failed for good."""


class ChecksumError(FetchError):
    """A complete download differs from the expected checksum."""


class _Retry(Exception):
    """An answer worth another attempt, with the server's requested wait."""

    def __init__(self, reason: str, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after = retry_after


@dataclass(frozen=True)
class Fetched:
    """A downloaded file that passed its checks."""

    path: Path
    bytes: int
    sha256: str
    md5: str
    attempts: int


def parse_retry_after(
    value: str | None, now: dt.datetime | None = None
) -> float | None:
    """Seconds asked for by a ``Retry-After`` header (a number or an HTTP date)."""
    if not value:
        return None
    text = value.strip()
    if text.isdigit():
        return float(text)
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.UTC)
    current = now or dt.datetime.now(dt.UTC)
    return max((when - current).total_seconds(), 0.0)


def backoff_seconds(
    attempt: int,
    retry_after: float | None = None,
    *,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    rng: Callable[[], float] = random.random,
) -> float:
    """Wait before the next attempt: exponential with jitter, never shorter than
    what the server asked for, and never longer than five minutes."""
    exponential = min(max_delay, base_delay * 2.0 ** (attempt - 1))
    wait = exponential * (0.5 + 0.5 * rng())
    if retry_after is not None:
        wait = max(wait, retry_after)
    return min(wait, MAX_RETRY_AFTER)


class _Hasher:
    def __init__(self) -> None:
        self.sha256 = hashlib.sha256()
        self.md5 = hashlib.md5()
        self.size = 0

    def update(self, chunk: bytes) -> None:
        self.sha256.update(chunk)
        self.md5.update(chunk)
        self.size += len(chunk)

    @classmethod
    def of_file(cls, path: Path) -> _Hasher:
        hasher = cls()
        if path.exists():
            with path.open("rb") as handle:
                while chunk := handle.read(CHUNK):
                    hasher.update(chunk)
        return hasher


def _attempt(
    session: requests.Session,
    url: str,
    part: Path,
    hasher: _Hasher,
    timeout: tuple[float, float],
) -> _Hasher:
    """One request. Appends to ``part`` when the server resumes, restarts it
    otherwise. Returns the hasher of everything now in ``part``."""
    offset = hasher.size
    # identity: the bytes on the wire are the bytes of the file, so a byte
    # offset means the same thing on both sides.
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    with session.get(url, headers=headers, stream=True, timeout=timeout) as response:
        status = response.status_code
        if status == 416:
            # The kept part does not fit the remote file any more: start over.
            part.unlink(missing_ok=True)
            raise _Retry("range not satisfiable, restarting")
        if status in RETRY_STATUS or status >= 500:
            raise _Retry(
                f"HTTP {status}",
                parse_retry_after(response.headers.get("Retry-After")),
            )
        if status >= 400:
            raise FetchError(f"{url}: HTTP {status}")
        expected_total: int | None = None
        resumed = False
        if status == 206 and offset:
            match = _CONTENT_RANGE.match(response.headers.get("Content-Range", ""))
            if match and int(match.group(1)) == offset:
                resumed = True
                if match.group(3) != "*":
                    expected_total = int(match.group(3))
        if not resumed:
            hasher = _Hasher()
            length = response.headers.get("Content-Length")
            if length is not None and length.isdigit() and status == 200:
                expected_total = int(length)
        part.parent.mkdir(parents=True, exist_ok=True)
        with part.open("ab" if resumed else "wb") as handle:
            for chunk in response.iter_content(chunk_size=CHUNK):
                handle.write(chunk)
                hasher.update(chunk)
    if expected_total is not None and hasher.size != expected_total:
        raise _Retry(f"body ended at {hasher.size} of {expected_total} bytes")
    return hasher


def fetch(
    url: str,
    dest: Path,
    *,
    sha256: str | None = None,
    md5: str | None = None,
    session: requests.Session | None = None,
    max_attempts: int = 6,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    timeout: tuple[float, float] = (15.0, 180.0),
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
) -> Fetched:
    """Download ``url`` to ``dest`` and return its size and checksums.

    With ``sha256`` or ``md5`` the download is accepted only when it matches.
    On a mismatch the partial file is removed and ``ChecksumError`` is raised.
    """
    part = dest.with_name(dest.name + ".part")
    own_session = session is None
    active = session or requests.Session()
    # A part left by a killed run is resumed: hash what is already there.
    hasher = _Hasher.of_file(part)
    attempts = 0
    try:
        while True:
            attempts += 1
            try:
                hasher = _attempt(active, url, part, hasher, timeout)
                break
            except (
                _Retry,
                requests.exceptions.ChunkedEncodingError,
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
            ) as error:
                if attempts >= max_attempts:
                    raise FetchError(
                        f"{url}: gave up after {attempts} attempts ({error})"
                    ) from error
                retry_after = getattr(error, "retry_after", None)
                # Whatever reached the disk is kept for the Range request.
                hasher = _Hasher.of_file(part)
                sleep(
                    backoff_seconds(
                        attempts,
                        retry_after,
                        base_delay=base_delay,
                        max_delay=max_delay,
                        rng=rng,
                    )
                )
    finally:
        if own_session:
            active.close()
    found_sha256, found_md5 = hasher.sha256.hexdigest(), hasher.md5.hexdigest()
    if (sha256 is not None and found_sha256 != sha256) or (
        md5 is not None and found_md5 != md5
    ):
        part.unlink(missing_ok=True)
        expected = f"sha256 {sha256}" if sha256 is not None else f"md5 {md5}"
        found = found_sha256 if sha256 is not None else found_md5
        raise ChecksumError(f"{url}: expected {expected}, received {found}")
    os.replace(part, dest)
    return Fetched(dest, hasher.size, found_sha256, found_md5, attempts)


def gzip_file(source: Path, dest: Path) -> None:
    """Gzip ``source`` into ``dest`` with no name and no timestamp in the header,
    so the same content and zlib build give the same bytes. Atomic."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_name(dest.name + ".tmp")
    with (
        source.open("rb") as raw,
        temporary.open("wb") as out,
        gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as packed,
    ):
        shutil.copyfileobj(raw, packed, CHUNK)
    os.replace(temporary, dest)


def fetch_gzipped(
    url: str,
    dest: Path,
    *,
    sha256: str | None = None,
    check: Callable[[Path], None] | None = None,
    session: requests.Session | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Fetched:
    """Download a plain file and store it gzip-compressed at ``dest``.

    The checksum and size returned describe the downloaded bytes, which are the
    bytes ``dest`` decompresses to. ``check`` runs on the downloaded file before
    it is stored (the header contract), so a wrong answer never reaches ``dest``.
    """
    if dest.suffix != ".gz":
        raise ValueError(f"{dest.name}: destination must end in .gz")
    staging = config.root() / str(config.DUCKDB_SETTINGS["temp_directory"]) / "fetch"
    staging.mkdir(parents=True, exist_ok=True)
    raw = staging / dest.name.removesuffix(".gz")
    try:
        fetched = fetch(url, raw, sha256=sha256, session=session, sleep=sleep)
        if check is not None:
            check(raw)
        gzip_file(raw, dest)
    finally:
        raw.unlink(missing_ok=True)
    return Fetched(dest, fetched.bytes, fetched.sha256, fetched.md5, fetched.attempts)
