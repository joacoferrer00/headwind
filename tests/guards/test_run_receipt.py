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


def test_a_warning_is_recorded_by_name(tmp_path: Path) -> None:
    path = tmp_path / "run_results.json"
    results = [
        {"unique_id": "test.p.t.0a1b", "status": "pass", "failures": 0},
        {"unique_id": "test.p.u.0a1b", "status": "warn", "failures": 9},
    ]
    path.write_text(json.dumps({"results": results}), encoding="utf-8")
    assert cli._dbt_warnings(path) == [{"test": "u", "rows": 9}]


def test_a_failing_code_test_stops_before_the_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []

    def stage(name: str, **kwargs: Any) -> int:
        ran.append(name)
        return 0

    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    monkeypatch.setattr(cli, "_source_state", dict)
    monkeypatch.setattr(cli, "_call", stage)
    monkeypatch.setattr(cli, "_build", lambda tier: 0)
    monkeypatch.setattr(cli, "_pytest", lambda tier, target: 1)
    assert cli.main(["full"]) == 1
    assert ran == ["ingest", "analyse_official", "analyse_flights"]


def test_output_hashes_follow_content_and_ignore_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    path.write_bytes(b"[1]\n")
    before = cli.output_hashes(tmp_path)
    path.write_bytes(b"[1]\r\n")
    assert cli.output_hashes(tmp_path) == before
    path.write_bytes(b"[2]\n")
    assert cli.output_hashes(tmp_path) != before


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
    """Same model and analysis code, same rows per layer, no failed dbt node.

    The next test ties the receipt to the bytes of the result files.
    """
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


def test_published_receipt_holds_the_hash_of_every_result_file() -> None:
    """An export of its own, or an edit by hand, leaves the receipt behind."""
    _, receipt = _published()
    assert receipt.get("outputs") == cli.output_hashes(config.paths("full").site_data)


def test_results_use_the_registered_bootstrap_draws() -> None:
    meta, _ = _published()
    text = (ROOT / "analysis" / "prereg.toml").read_text(encoding="utf-8")
    assert (
        meta["bootstrap_draws"] == tomllib.loads(text)["inference"]["bootstrap_draws"]
    )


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
