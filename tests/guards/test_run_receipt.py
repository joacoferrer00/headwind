"""The run receipt counts what ran, and the published one is of the published run."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from headwind import cli, config

ROOT = Path(__file__).resolve().parents[2]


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


def test_a_full_run_hashes_every_source_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def failing_stage(stage: str, **kwargs: Any) -> int:
        calls.append({"stage": stage, **kwargs})
        return 1

    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    monkeypatch.setattr(cli, "_source_state", dict)
    monkeypatch.setattr(cli, "_call", failing_stage)
    assert cli.main(["full"]) == 1
    assert calls == [{"stage": "ingest", "tier": "full", "only": None, "verify": True}]


def test_an_edit_during_the_run_voids_the_receipt() -> None:
    assert cli._publish_run_receipt({"code_hash": "another"}) == 1


def _published() -> tuple[dict[str, Any], dict[str, Any]]:
    """The committed result identity and run receipt. Neither may be absent."""
    paths = config.paths("full")
    receipt = paths.site_receipts / "run.json"
    assert receipt.exists(), f"{receipt} is written by `uv run headwind full`"
    meta = json.loads((paths.site_data / "meta.json").read_text(encoding="utf-8"))
    return meta, json.loads(receipt.read_text(encoding="utf-8"))


def test_published_receipt_is_of_the_run_behind_the_results() -> None:
    """Only a complete full run writes the receipt, so an equal hash means that
    build, analysis and export all ran on the code of the result files."""
    meta, receipt = _published()
    assert receipt["code_hash"] == meta["code_hash"]
    rows = {layer: sum(years.values()) for layer, years in receipt["rows"].items()}
    counts = meta["counts"]
    assert rows == {
        "bronze": counts["source_rows"],
        "scoped": counts["scoped_flights"],
        "analysed": counts["arrivals_analysed"],
    }
    assert receipt["dbt"]["error"] == receipt["dbt"]["skip"] == 0


def test_published_receipt_names_the_locked_tool_versions() -> None:
    _, receipt = _published()
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {package["name"]: package.get("version") for package in lock["package"]}
    versions = dict(receipt["versions"])
    assert versions.pop("python").startswith("3.11.")
    assert versions == {
        tool: locked[tool]
        for tool in ("duckdb", "dbt-core", "dbt-duckdb", "numpy", "scipy")
    }


def test_documents_quote_the_published_row_counts() -> None:
    paths = config.paths("full")
    meta = json.loads((paths.site_data / "meta.json").read_text(encoding="utf-8"))
    for name in ("README.md", "docs/DATA.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for key in ("source_rows", "scoped_flights", "arrivals_analysed"):
            assert f"{meta['counts'][key]:,}" in text, f"{name}: {key}"
