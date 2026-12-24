"""Result files and receipts hold no identifier, no thin estimate, no local detail.

``HEADWIND_SITE_DATA_DIR`` and ``HEADWIND_SITE_RECEIPTS_DIR`` point the guard at
another tier, for example ``data/demo/site_data`` and ``data/demo/receipts``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from headwind.checks import export_guard


@pytest.mark.parametrize(
    "payload",
    [
        {"rows": [{"icao24": "000000"}]},
        {"rows": [{"Callsign": "ZZ1"}]},
        {"flight_id": 1},
        {"rows": [{"estimate": 1.0, "n_treated": 29, "n_control": 500}]},
        {"rows": [{"air_day_estimate": 1.0, "n_arrivals": 3}]},
        {"points": [{"x": 0.4, "n_treated": 12}]},
        {"note": "C:\\data\\flights"},
        {"note": "read from /home/someone/data"},
    ],
)
def test_bad_payloads_are_caught(tmp_path: Path, payload: Any) -> None:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert export_guard.file_problems(path)


def test_clean_payload_passes(tmp_path: Path) -> None:
    payload = {
        "rows": [
            {"estimate": 1.0, "n_treated": 30, "n_control": 500},
            {"estimate": None, "n_treated": 4},
        ],
        "source": "https://ansperformance.eu/data/",
    }
    path = tmp_path / "good.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert export_guard.file_problems(path) == []


def test_oversized_result_is_caught(tmp_path: Path) -> None:
    path = tmp_path / "big.json"
    path.write_text(json.dumps({"a": "x" * export_guard.MAX_RESULT_BYTES}), "utf-8")
    assert export_guard.file_problems(path)


def test_user_name_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_guard.getpass, "getuser", lambda: "somebody")
    assert export_guard.text_problems('{"by": "Somebody"}')


def test_result_files() -> None:
    files = sorted(export_guard.data_dir().glob("*.json"))
    if not files:
        pytest.skip(f"no result files in {export_guard.data_dir()} yet")
    problems = [line for path in files for line in export_guard.file_problems(path)]
    assert problems == []


def test_receipts() -> None:
    files = sorted(export_guard.receipts_dir().glob("*.json"))
    if not files:
        pytest.skip(f"no receipts in {export_guard.receipts_dir()} yet")
    problems = [
        line
        for path in files
        for line in export_guard.file_problems(path, max_bytes=None)
    ]
    assert problems == []
