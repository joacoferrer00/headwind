"""The public text follows the writing rules."""

from __future__ import annotations

from pathlib import Path

import pytest

from headwind.checks import text_lint

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("A gap \u2014 small.", "dash"),
        ("From 2019\u20132022.", "dash"),
        ("A gap &mdash; small.", "dash"),
        ("It is not only fast.", "contrast"),
        ("It is not just fast.", "contrast"),
        ("This is not a ranking, but a comparison.", "contrast"),
        ("This is not a ranking\nof airports but a comparison.", "contrast"),
        ("Written during a job search.", "topic"),
        ("Useful in interviews.", "topic"),
        ("Built with Claude.", "topic"),
        ("An LLM wrote it.", "topic"),
    ],
)
def test_each_rule_catches_its_case(text: str, rule: str) -> None:
    assert [finding.rule for finding in text_lint.lint_text(text)] == [rule]


@pytest.mark.parametrize(
    "text",
    [
        "The ratio does not change. But the count does.",
        "Rows without a report are not benign.\n\nBut they are counted.",
        "| not filled | but listed |",
        "Traffic levels come from official counts, never from raw tracks.",
    ],
)
def test_plain_statements_pass(text: str) -> None:
    assert text_lint.lint_text(text) == []


def test_finding_reports_the_line_where_it_starts() -> None:
    text = "First line.\nSecond line is not a list\nbut a sentence."
    assert [finding.line for finding in text_lint.lint_text(text)] == [2]


def test_public_text_is_clean() -> None:
    files = text_lint.public_files(ROOT)
    assert ROOT / "README.md" in files
    assert ROOT / "docs" / "analysis-plan.md" in files
    assert not [path for path in files if "dbt_packages" in path.parts]
    assert text_lint.lint(ROOT) == []
