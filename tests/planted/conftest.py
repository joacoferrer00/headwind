"""Fixtures of the planted-truth tests: the demo database and the analysis on it.

The tests read the database that ``headwind demo`` builds from the synthetic
world (``headwind synth``, ``ingest`` and ``build`` on the demo tier). The
expected values are the constants of ``headwind.synth.generate``, the module
that plants them. The flight analysis is recomputed here from the database,
so a change in the analysis code is tested without another ``headwind analyse``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import duckdb
import pytest

from headwind import cli, config
from headwind.analysis import flights


@pytest.fixture(scope="session")
def demo() -> Iterator[duckdb.DuckDBPyConnection]:
    """The built demo database, read-only."""
    database = config.paths("demo").database
    if not database.exists():
        pytest.fail(
            "the demo database is missing: run `uv run headwind demo`, or the "
            "stages synth, ingest and build on the demo tier, before these tests",
            pytrace=False,
        )
    connection = config.connect("demo", read_only=True)
    yield connection
    connection.close()


@pytest.fixture(scope="session")
def prereg() -> dict[str, Any]:
    return flights.load_prereg()


@pytest.fixture(scope="session")
def results(demo: duckdb.DuckDBPyConnection, prereg: dict[str, Any]) -> dict[str, Any]:
    """The flight analysis on the demo database, with the demo bootstrap draws."""
    return flights.analyse(demo, prereg, draws=cli.DEMO_BOOTSTRAP_DRAWS)
