"""Quality gates: mutations, text lint, export guards.

``headwind check`` runs every check, reports each one and exits 1 when any of
them fails. ``--only NAME`` runs a single one. Kept import-light: the other
modules of this package load it first.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable

from headwind import config

SQL_MODELS = "headwind_dbt/models"
UNKNOWN_CHECK = 2


def _module(*arguments: str) -> int:
    """Run ``python -m ...`` from the repository root with this interpreter."""
    command = [sys.executable, "-m", *arguments]
    return subprocess.run(command, cwd=config.root(), check=False).returncode


def _sqlfluff() -> int:
    root = config.root()
    if not (root / SQL_MODELS).is_dir():
        print(f"sqlfluff: skipped, {SQL_MODELS} does not exist")
        return 0
    project = config.DBT_PROJECT_DIR
    if not (root / project / "dbt_packages").is_dir():
        code = _module(
            "dbt.cli.main",
            "deps",
            "--project-dir",
            project,
            "--profiles-dir",
            project,
        )
        if code != 0:
            return code
    # The dbt templater compiles against the demo profile, and dbt-duckdb does
    # not create the folder of its database.
    config.paths("demo").database.parent.mkdir(parents=True, exist_ok=True)
    return _module("sqlfluff", "lint", SQL_MODELS)


def _text() -> int:
    from headwind.checks import text_lint

    return text_lint.main(config.root())


CHECKS: dict[str, Callable[[], int]] = {
    "ruff": lambda: _module("ruff", "check", "."),
    "format": lambda: _module("ruff", "format", "--check", "."),
    "mypy": lambda: _module("mypy", "--strict", "src"),
    "sqlfluff": _sqlfluff,
    "pytest": lambda: _module("pytest", "--ignore=tests/guards", "-q"),
    "text": _text,
    "guards": lambda: _module("pytest", "tests/guards", "-q", "-rs"),
}


def run(only: str | None) -> int:
    if only is not None and only not in CHECKS:
        print(f"unknown check {only!r}; choose from {', '.join(CHECKS)}")
        return UNKNOWN_CHECK
    failed: list[str] = []
    for name in [only] if only else list(CHECKS):
        print(f"--- {name}", flush=True)
        if CHECKS[name]() != 0:
            failed.append(name)
    if failed:
        print(f"headwind check: FAILED ({', '.join(failed)})")
        return 1
    print("headwind check: passed")
    return 0
