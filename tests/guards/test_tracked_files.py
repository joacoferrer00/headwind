"""No data file, no flight file and nothing large enters the repository."""

from __future__ import annotations

from pathlib import Path

import pytest

from headwind.checks import export_guard

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "name",
    [
        "data/bronze/flights.parquet",
        "notes/month.csv.gz",
        "tests/fixtures/flightlist_20190101_20190131.csv",
        "data/headwind.duckdb",
    ],
)
def test_forbidden_names_are_caught(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x")
    assert export_guard.tracked_problems(tmp_path, [name])


def test_large_files_pass_only_on_the_allowlist(tmp_path: Path) -> None:
    names = [
        "data/reference/eurocontrol/big.csv.gz",
        "src/headwind/site/approach/vendor/three.js",
        "docs/big.svg",
    ]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x" * (export_guard.MAX_TRACKED_BYTES + 1))
    problems = export_guard.tracked_problems(tmp_path, names)
    assert [problem.split(":")[0] for problem in problems] == ["docs/big.svg"]


@pytest.mark.parametrize(
    "name",
    ["planted.bin", "src/headwind/site/approach/assets/airliner.glb"],
)
def test_a_two_megabyte_file_is_caught(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * (2 * export_guard.MAX_TRACKED_BYTES))
    assert export_guard.tracked_problems(tmp_path, [name]) == [
        f"{name}: over 1 MB and not on the allowlist"
    ]


def test_repository_holds_no_forbidden_file() -> None:
    names = export_guard.repository_files(ROOT)
    assert "pyproject.toml" in names
    assert export_guard.tracked_problems(ROOT, names) == []
