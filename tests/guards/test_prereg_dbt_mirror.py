"""The dbt vars say what ``analysis/prereg.toml`` and ``config`` say.

``headwind build`` passes the airport counts of the tier to dbt. A var of
``dbt_project.yml`` that carries the name of a prereg key holds one of the
values registered under that name.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import yaml

from headwind import config
from headwind.checks.export_guard import objects

ROOT = Path(__file__).resolve().parents[2]
# Vars whose registered value goes by another name, tested on their own below.
NOT_NAMED_AFTER_A_KEY = {"period_start", "period_end", "baseline_year"}


def _prereg() -> dict[str, Any]:
    return tomllib.loads((ROOT / "analysis" / "prereg.toml").read_text("utf-8"))


def _project_vars() -> dict[str, Any]:
    path = ROOT / config.DBT_PROJECT_DIR / "dbt_project.yml"
    found: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))["vars"]
    return found


def test_airport_counts_of_the_real_tiers_are_the_registered_ones() -> None:
    selection = _prereg()["selection"]
    for tier in ("official", "full"):
        passed = config.dbt_vars(tier)
        assert passed["n_study"] == selection["n_study"], tier
        assert passed["n_reserve"] == selection["n_reserve"], tier


def test_project_defaults_are_the_demo_tier() -> None:
    defaults = _project_vars()
    for name, value in config.dbt_vars("demo").items():
        assert defaults[name] == value, name


def test_project_vars_named_after_a_prereg_key_hold_its_value() -> None:
    registered: dict[str, list[Any]] = {}
    for table in objects(_prereg()):
        for key, value in table.items():
            registered.setdefault(key, []).append(value)
    for name, value in _project_vars().items():
        if name in config.dbt_vars("demo") or name in NOT_NAMED_AFTER_A_KEY:
            continue
        assert name in registered, f"{name} has no key in prereg.toml"
        assert value in registered[name], name


def test_period_and_baseline_vars_are_the_registered_ones() -> None:
    project = _project_vars()
    years = (config.STUDY_YEARS[0], config.STUDY_YEARS[-1])
    assert project["period_start"] == f"{years[0]}-01-01"
    assert project["period_end"] == f"{years[1]}-12-31"
    assert project["baseline_year"] == _prereg()["baseline"]["year"]
