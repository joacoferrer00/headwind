"""The run receipt counts what ran: dbt results of one tier and passed tests."""

from __future__ import annotations

import json
from pathlib import Path

from headwind import cli


def test_the_exposure_no_op_is_not_a_skip(tmp_path: Path) -> None:
    path = tmp_path / "run_results.json"
    results = [
        {"unique_id": "model.p.m", "status": "success"},
        {"unique_id": "test.p.t", "status": "pass"},
        {"unique_id": "test.p.u", "status": "skipped"},
        {"unique_id": "unit_test.p.v", "status": "pass"},
        {"unique_id": "exposure.p.site", "status": "no-op"},
    ]
    path.write_text(json.dumps({"results": results}), encoding="utf-8")
    assert cli._dbt_counts(path) == {
        "pass": 3,
        "warn": 0,
        "error": 0,
        "skip": 1,
        "data_tests": 2,
        "unit_tests": 1,
    }


def test_each_tier_has_its_own_run_results() -> None:
    assert len({cli._run_results(tier) for tier in ("demo", "official", "full")}) == 3


def test_passed_tests_leave_out_failed_and_skipped(tmp_path: Path) -> None:
    path = tmp_path / "pytest.xml"
    path.write_text(
        '<testsuites><testsuite tests="10" failures="1" errors="2" skipped="3"/>'
        "</testsuites>",
        encoding="utf-8",
    )
    assert cli._passed_tests(path) == 4
