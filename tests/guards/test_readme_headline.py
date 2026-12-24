"""The README states the headline and the second line of the full run verbatim."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from headwind.checks.export_guard import data_dir

ROOT = Path(__file__).resolve().parents[2]


def test_readme_holds_the_headline_and_the_second_line() -> None:
    path = data_dir() / "meta.json"
    if not path.exists():
        pytest.skip(f"{path} does not exist yet")
    meta = json.loads(path.read_text(encoding="utf-8"))
    if meta["data_kind"] != "full":
        pytest.skip(f"data_kind is {meta['data_kind']}; only a full run is quoted")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    # A block quote or a wrapped paragraph still counts as verbatim text.
    flat = " ".join(readme.replace("\n>", "\n").split())
    for key in ("headline", "second_line"):
        assert " ".join(meta[key].split()) in flat, key
