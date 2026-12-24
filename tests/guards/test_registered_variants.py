"""Every variant registered in ``prereg.toml`` is reported."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from headwind.checks.export_guard import data_dir, objects

ROOT = Path(__file__).resolve().parents[2]
# Recovery against other base years is an official-tier result, so it is
# reported in the recovery and original-question files.
BASE_YEAR = "base_year_recovery"


def _registered() -> set[str]:
    text = (ROOT / "analysis" / "prereg.toml").read_text(encoding="utf-8")
    prereg = tomllib.loads(text)
    ids = {prereg["primary"]["id"]}
    for spec in prereg["decision_specs"]:
        ids |= {spec["p_id"], spec["l_id"]}
    return ids | {spec["id"] for spec in prereg["reported_specs"]}


def _load(name: str) -> Any:
    path = data_dir() / name
    if not path.exists():
        pytest.skip(f"{path} does not exist yet")
    return json.loads(path.read_text(encoding="utf-8"))


def test_sensitivity_reports_every_variant() -> None:
    rows = objects(_load("sensitivity.json"))
    reported = {row["variant"] for row in rows if "variant" in row}
    assert _registered() - {BASE_YEAR} - reported == set()


def test_base_year_variants_of_recovery_are_reported() -> None:
    assert BASE_YEAR in _registered()
    keys = {key for row in objects(_load("recovery.json")) for key in row}
    assert {"ratio_2022_vs_2018", "ratio_2022_vs_mean"} <= keys


def test_base_year_variants_of_the_original_question_are_reported() -> None:
    rows = objects(_load("original_question.json"))
    reported = {row["variant"] for row in rows if "variant" in row}
    assert {"base_2018", "base_mean"} <= reported
