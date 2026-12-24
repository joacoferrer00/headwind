"""The committed result files were made by the code that is in the tree."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from headwind.checks import stale
from headwind.checks.export_guard import data_dir


def _tree(root: Path, content: bytes) -> str:
    model = root / "headwind_dbt" / "models" / "m.sql"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(content)
    return stale.code_hash(root)


def test_hash_ignores_line_endings_and_follows_content(tmp_path: Path) -> None:
    unix = _tree(tmp_path, b"select 1\n")
    assert _tree(tmp_path, b"select 1\r\n") == unix
    assert _tree(tmp_path, b"select 2\n") != unix


def test_hash_ignores_caches_and_files_outside_the_scope(tmp_path: Path) -> None:
    before = _tree(tmp_path, b"select 1\n")
    for name in ("src/headwind/analysis/__pycache__/a.pyc", "src/headwind/cli.py"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    assert stale.code_hash(tmp_path) == before


def test_a_wrong_hash_is_reported(tmp_path: Path) -> None:
    current = _tree(tmp_path, b"select 1\n")
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"code_hash": current}), encoding="utf-8")
    assert stale.stale_reason(meta, tmp_path) is None
    _tree(tmp_path, b"select 2\n")
    assert stale.stale_reason(meta, tmp_path)


def test_result_files_match_the_code() -> None:
    meta = data_dir() / "meta.json"
    if not meta.exists():
        pytest.skip(f"{meta} does not exist yet")
    assert stale.stale_reason(meta) is None
