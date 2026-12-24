"""The stale-export guard: committed result files match the code that makes them.

``code_hash`` covers exactly the code that can move a published number, with LF
line endings so that Windows and CI agree. ``export`` writes it into
``meta.json`` by calling this function, and the guard recomputes it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from headwind import config

HASH_SCOPE: tuple[str, ...] = (
    "headwind_dbt/models",
    "headwind_dbt/macros",
    "headwind_dbt/seeds",
    "headwind_dbt/dbt_project.yml",
    "headwind_dbt/profiles.yml",
    "src/headwind/analysis",
    "src/headwind/ingest",
    "src/headwind/export.py",
    "src/headwind/schemas.py",
    "src/headwind/config.py",
    "analysis/prereg.toml",
)


def hashed_files(root: Path) -> list[Path]:
    """The files of the scope, ordered by their path relative to ``root``."""
    found: list[Path] = []
    for entry in HASH_SCOPE:
        path = root / entry
        if path.is_file():
            found.append(path)
            continue
        found.extend(
            child
            for child in path.rglob("*")
            if child.is_file()
            and child.suffix != ".pyc"
            and not any(
                part == "__pycache__" or part.startswith(".")
                for part in child.relative_to(path).parts
            )
        )
    return sorted(found, key=lambda item: item.relative_to(root).as_posix())


def code_hash(root: Path | None = None) -> str:
    """sha256 over the path and LF-normalised content of every file in scope."""
    base = config.root() if root is None else root
    digest = hashlib.sha256()
    for path in hashed_files(base):
        digest.update(path.relative_to(base).as_posix().encode("utf-8") + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def stale_reason(meta_file: Path, root: Path | None = None) -> str | None:
    """Why the result files are stale, or ``None`` when they match the code."""
    recorded = json.loads(meta_file.read_text(encoding="utf-8")).get("code_hash")
    current = code_hash(root)
    if recorded == current:
        return None
    return (
        f"{meta_file.name} holds code_hash {recorded} and the code hashes to "
        f"{current}: run the export again"
    )
