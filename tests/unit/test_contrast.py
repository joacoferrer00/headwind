"""Contrast of the site tokens: text at 4.5:1 or more, marks at 3:1 or more."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from headwind.checks.contrast import ratio, tokens

CSS = Path(__file__).parents[2] / "src/headwind/site/static/tokens.css"
TOKENS = tokens(CSS.read_text(encoding="utf-8"))

TEXT = [
    ("ink", "paper"),
    ("ink", "desk"),
    ("ink", "focus"),
    ("ink-soft", "paper"),
    ("ink-soft", "desk"),
    ("ink-soft", "focus"),
    ("paper", "ink"),
    ("paper", "blue"),
]
MARKS = [
    (mark, paper)
    for mark in ("ink", "blue", "ochre", "grey")
    for paper in ("paper", "desk", "focus")
]


@pytest.mark.parametrize(("text", "paper"), TEXT)
def test_text(text: str, paper: str) -> None:
    assert ratio(TOKENS[text], TOKENS[paper]) >= 4.5


@pytest.mark.parametrize(("mark", "paper"), MARKS)
def test_marks(mark: str, paper: str) -> None:
    assert ratio(TOKENS[mark], TOKENS[paper]) >= 3.0


def test_no_colour_outside_the_tokens() -> None:
    site = CSS.parents[1]
    sources = [
        site / "static/page.css",
        *site.glob("*.py"),
        *(site / "templates").iterdir(),
    ]
    for path in sources:
        found = re.findall(r"#[0-9a-fA-F]{6}\b", path.read_text(encoding="utf-8"))
        assert not found, f"{path.name}: {found}"
