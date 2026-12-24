"""What may leave the machine: result files, receipts and tracked files.

The OpenSky terms forbid redistributing rows and require that aircraft
identifiers are removed, and no published estimate rests on fewer than 30
flights. Result files are read as JSON objects whose rows are objects.
"""

from __future__ import annotations

import fnmatch
import getpass
import json
import os
import platform
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from headwind import config

# Where the guards read result files and receipts; the defaults are committed.
DATA_DIR_ENV = "HEADWIND_SITE_DATA_DIR"
RECEIPTS_DIR_ENV = "HEADWIND_SITE_RECEIPTS_DIR"

FORBIDDEN_KEYS = frozenset({"icao24", "registration", "callsign", "flight_id"})
MIN_FLIGHTS = 30
COUNT_KEYS = ("n_treated", "n_control", "n_flights", "n_arrivals")
ESTIMATE_KEYS = frozenset({"estimate", "x", "x_shrunk", "penalty_shrunk"})
MAX_RESULT_BYTES = 300 * 1024

# A drive letter, a UNC share or a Unix folder that only exists on a machine.
ABSOLUTE_PATH = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:[\\/]"
    r"|\\\\\\\\\w"
    r"|(?<![\w.:/-])/(?:home|Users|tmp|var|mnt|root|opt|github|private)/"
)
# Account and host names too generic to identify anyone.
GENERIC_NAMES = frozenset({"root", "user", "runner", "admin", "localhost"})

MAX_TRACKED_BYTES = 1024 * 1024
LARGE_ALLOWED = ("data/reference/*", "src/headwind/site/approach/vendor/*")


def data_dir() -> Path:
    return Path(os.environ.get(DATA_DIR_ENV) or config.paths("full").site_data)


def receipts_dir() -> Path:
    return Path(os.environ.get(RECEIPTS_DIR_ENV) or config.paths("full").site_receipts)


def objects(value: Any) -> Iterator[dict[str, Any]]:
    """Every JSON object inside ``value``, itself included."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def private_names() -> set[str]:
    names = {getpass.getuser(), platform.node()}
    return {
        name for name in names if len(name) >= 4 and name.lower() not in GENERIC_NAMES
    }


def text_problems(text: str) -> list[str]:
    """Absolute paths, user names and host names in the text of a file."""
    problems: list[str] = []
    if ABSOLUTE_PATH.search(text):
        problems.append("holds an absolute path")
    for name in private_names():
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
            problems.append("holds the user or host name of this machine")
    return problems


def payload_problems(payload: Any) -> list[str]:
    """Identifier keys and estimates that rest on too few flights."""
    problems: list[str] = []
    for row in objects(payload):
        identifiers = sorted(key for key in row if key.lower() in FORBIDDEN_KEYS)
        problems += [f"holds the key {key}" for key in identifiers]
        estimated = any(
            value is not None and (key in ESTIMATE_KEYS or key.endswith("_estimate"))
            for key, value in row.items()
        )
        if not estimated:
            continue
        for key in COUNT_KEYS:
            count = row.get(key)
            if count is not None and count < MIN_FLIGHTS:
                problems.append(f"publishes an estimate with {key} = {count}")
    return problems


def file_problems(path: Path, *, max_bytes: int | None = MAX_RESULT_BYTES) -> list[str]:
    content = path.read_bytes()
    text = content.decode("utf-8")
    problems = text_problems(text) + payload_problems(json.loads(text))
    if max_bytes is not None and len(content) > max_bytes:
        problems.append(f"is {len(content)} bytes, over {max_bytes}")
    return [f"{path.name} {problem}" for problem in problems]


def repository_files(root: Path) -> list[str]:
    """Tracked files plus new ones that git would accept."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    names = listed.stdout.decode("utf-8").split("\0")
    return sorted(name for name in names if name and (root / name).is_file())


def tracked_problems(root: Path, names: list[str]) -> list[str]:
    """Files that must never be committed."""
    problems: list[str] = []
    for name in names:
        lower = name.lower()
        if lower.endswith((".parquet", ".duckdb")):
            problems.append(f"{name}: data files stay local")
        if lower.endswith(".csv.gz") and not name.startswith("data/reference/"):
            problems.append(f"{name}: a compressed CSV outside data/reference")
        if "flightlist_" in lower.rsplit("/", 1)[-1]:
            problems.append(f"{name}: an OpenSky flight file")
        if (root / name).stat().st_size > MAX_TRACKED_BYTES and not any(
            fnmatch.fnmatch(name, pattern) for pattern in LARGE_ALLOWED
        ):
            problems.append(f"{name}: over 1 MB and not on the allowlist")
    return problems
