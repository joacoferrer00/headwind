"""Lint of the public text: README, docs, site pages and dbt descriptions.

Three rules: no em-dash or en-dash, no contrast construction ("not only", "not
just", "not X, but Y"), and none of the topics that do not belong in a public
repository of an analysis. Lines of one paragraph are joined before matching, so
a sentence wrapped over two lines is still caught.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

PUBLIC_TEXT: tuple[str, ...] = (
    "README.md",
    "CONVENTIONS.md",
    "DATA_LICENSES.md",
    "docs/**/*.md",
    "headwind_dbt/**/*.md",
    "headwind_dbt/**/*.yml",
    "headwind_dbt/**/*.yaml",
    "src/headwind/site/**/*.html",
    "src/headwind/site/**/*.j2",
    "src/headwind/site/**/*.jinja",
    "src/headwind/site/**/*.md",
    "src/headwind/site/**/*.js",
    "src/headwind/site/**/*.json",
    "src/headwind/site/**/*.svg",
)
# Third-party and generated folders.
SKIPPED_PARTS = frozenset({"dbt_packages", "target", "logs", "vendor"})

RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "dash",
        re.compile("[\u2013\u2014]|&[mn]dash;|&#821[12];|\\\\u201[34]"),
    ),
    ("contrast", re.compile(r"\bnot\s+(?:only|just)\b", re.IGNORECASE)),
    (
        "contrast",
        re.compile(
            r"\bnot\b(?!\s+(?:only|just)\b)[^.;:!?|]{0,80}?\bbut\b", re.IGNORECASE
        ),
    ),
    (
        "topic",
        re.compile(
            r"\b(?:job[\s-]+(?:search|hunt)\w*|interview\w*|hiring|AI[\s-]+agents?"
            r"|claude|LLMs?|chatgpt)\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class Finding:
    line: int
    rule: str
    match: str


def _paragraphs(text: str) -> Iterator[list[tuple[int, str]]]:
    block: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            block.append((number, line.strip()))
        elif block:
            yield block
            block = []
    if block:
        yield block


def lint_text(text: str) -> list[Finding]:
    findings: list[Finding] = []
    for block in _paragraphs(text):
        joined = " ".join(line for _, line in block)
        for rule, pattern in RULES:
            for found in pattern.finditer(joined):
                end = -1
                for number, line in block:
                    end += len(line) + 1
                    if found.start() < end:
                        findings.append(Finding(number, rule, found.group(0)))
                        break
    return sorted(findings, key=lambda finding: (finding.line, finding.rule))


def public_files(root: Path) -> list[Path]:
    found = {
        path
        for pattern in PUBLIC_TEXT
        for path in root.glob(pattern)
        if path.is_file() and not SKIPPED_PARTS & set(path.relative_to(root).parts)
    }
    return sorted(found)


def lint(root: Path) -> list[str]:
    """Every finding under ``root`` as ``path:line: rule: text``."""
    return [
        f"{path.relative_to(root).as_posix()}:{finding.line}: "
        f"{finding.rule}: {finding.match!r}"
        for path in public_files(root)
        for finding in lint_text(path.read_text(encoding="utf-8"))
    ]


def main(root: Path) -> int:
    findings = lint(root)
    for finding in findings:
        print(finding.encode("ascii", "backslashreplace").decode("ascii"))
    print(f"text lint: {len(findings)} findings in {len(public_files(root))} files")
    return 1 if findings else 0
