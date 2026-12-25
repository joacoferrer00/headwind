"""Known values of the official tier, read from its result files.

The official tier is rebuilt from the committed EUROCONTROL files, so a few of
its numbers are fixed facts of those files:

- 2022 movements over 2019 movements: 0.744 at Frankfurt (EDDF) and 0.917 at
  Lisbon (LPPT).
- The selection rule returns the study and reserve airports of the seed
  ``study_airports``, which are the airports named in the analysis plan.

The files are read where ``headwind official`` writes them
(``data/official/site_data``) and where the full export commits them
(``site/data``). Run ``uv run headwind official`` first; with neither set
present there is nothing to compare and the tests are skipped.
"""

from __future__ import annotations

import csv
import json
from typing import Any

import pytest

from headwind import config

SEED = config.root() / config.DBT_PROJECT_DIR / "seeds" / "study_airports.csv"
RATIO_2022 = {"EDDF": 0.744, "LPPT": 0.917}

LOCATIONS = {
    "official run": config.paths("official").site_data,
    "committed": config.paths("full").site_data,
}


def _read(location: str, name: str) -> Any:
    path = LOCATIONS[location] / name
    if not path.exists():
        pytest.skip(f"{name} of the {location} files does not exist yet")
    return json.loads(path.read_text(encoding="utf-8"))


def _seed_roles() -> dict[str, set[str]]:
    roles: dict[str, set[str]] = {"study": set(), "reserve": set()}
    with SEED.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            roles[row["role"]].add(row["icao"])
    return roles


@pytest.mark.parametrize("location", list(LOCATIONS))
def test_2022_over_2019_at_frankfurt_and_lisbon(location: str) -> None:
    recovery = _read(location, "recovery.json")
    summary = {row["icao"]: row for row in recovery["summary"]}
    for icao, expected in RATIO_2022.items():
        assert round(summary[icao]["ratio_2022"], 3) == expected, icao
        # Both airports take 2019 as the baseline of every month.
        years = {
            row["baseline_year"] for row in recovery["monthly"] if row["icao"] == icao
        }
        assert years == {2019}, icao


@pytest.mark.parametrize("location", list(LOCATIONS))
def test_annual_ratio_is_the_sum_of_the_monthly_counts(location: str) -> None:
    recovery = _read(location, "recovery.json")
    summary = {row["icao"]: row for row in recovery["summary"]}
    for icao in RATIO_2022:
        months = [
            row
            for row in recovery["monthly"]
            if row["icao"] == icao and row["month"].startswith("2022")
        ]
        assert len(months) == 12, icao
        ratio = sum(row["official_movements"] for row in months) / sum(
            row["baseline_movements"] for row in months
        )
        assert summary[icao]["ratio_2022"] == pytest.approx(ratio, abs=1e-4), icao


@pytest.mark.parametrize("location", list(LOCATIONS))
def test_selected_airports_equal_the_seed(location: str) -> None:
    selection = _read(location, "selection.json")
    seed = _seed_roles()
    assert len(seed["study"]) == config.N_STUDY["official"]
    assert len(seed["reserve"]) == config.N_RESERVE["official"]
    for role, expected in seed.items():
        assert {row["icao"] for row in selection if row["role"] == role} == expected


@pytest.mark.parametrize("location", list(LOCATIONS))
def test_recovery_covers_every_selected_airport_and_month(location: str) -> None:
    recovery = _read(location, "recovery.json")
    seed = _seed_roles()
    airports = seed["study"] | seed["reserve"]
    assert {row["icao"] for row in recovery["summary"]} == airports
    assert len(recovery["monthly"]) == len(airports) * 48
