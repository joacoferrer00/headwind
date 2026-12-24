"""Colour tokens meet WCAG AA against the paper colour."""

from __future__ import annotations

from pathlib import Path

import pytest

from headwind.checks import contrast

ROOT = Path(__file__).resolve().parents[2]
TOKENS = ROOT / "src" / "headwind" / "site" / "static" / "tokens.css"


def test_ratio_of_black_on_white_is_21() -> None:
    assert contrast.ratio("000000", "ffffff") == pytest.approx(21.0)


def test_faint_text_and_faint_marks_are_caught() -> None:
    css = ":root { --paper: #fff; --ink: #999999; --blue: #cccccc; --rule: #eee; }"
    assert [line.split()[0] for line in contrast.problems(css)] == ["--ink", "--blue"]
    assert contrast.problems(":root { --ink: #000; }") == ["no --paper token"]


def test_site_tokens() -> None:
    if not TOKENS.exists():
        pytest.skip(f"{TOKENS.name} does not exist yet")
    assert contrast.problems(TOKENS.read_text(encoding="utf-8")) == []
