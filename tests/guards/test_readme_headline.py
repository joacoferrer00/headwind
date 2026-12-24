"""The README states the headline and the second line of the full run verbatim."""

from __future__ import annotations

import json
from pathlib import Path

from headwind import config

ROOT = Path(__file__).resolve().parents[2]


def test_readme_holds_the_headline_and_the_second_line() -> None:
    path = config.paths("full").site_data / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    assert meta["data_kind"] == "full", "the committed results come from a full run"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    # A block quote or a wrapped paragraph still counts as verbatim text.
    flat = " ".join(readme.replace("\n>", "\n").split())
    for key in ("headline", "second_line"):
        assert " ".join(meta[key].split()) in flat, key
