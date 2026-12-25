"""The separate SQL agrees with the committed results, and would show a gap."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from headwind import config
from headwind.checks import recalculate


def test_receipt_covers_the_committed_results() -> None:
    paths = config.paths("full")
    path = paths.site_receipts / recalculate.RECEIPT
    receipt = json.loads(path.read_text(encoding="utf-8"))
    meta = json.loads((paths.site_data / "meta.json").read_text(encoding="utf-8"))
    assert receipt["code_hash"] == meta["code_hash"]
    keys = {key for names in recalculate.KEYS.values() for key in names}
    for line in receipt["rows"]:
        labels = {key: line[key] for key in keys & set(line)}
        file = line["file"].removesuffix(".json")
        published = recalculate.published_row(paths.site_data, file, labels)
        assert line["published"] == published["estimate"], labels
        assert abs(line["recalculated"] - line["published"]) <= receipt["tolerance"]
        assert line["equal"], labels


def test_receipt_holds_both_sides_of_the_headline() -> None:
    path = config.paths("full").site_receipts / recalculate.RECEIPT
    rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    held = {(row.get("scope"), row.get("band"), row.get("role")) for row in rows}
    assert {
        ("pooled", "high", "arrival"),
        ("l_standardised", "high", "arrival"),
        ("l_standardised", "low", "arrival"),
        ("l_standardised", "difference", "arrival"),
    } <= held


def test_another_estimate_or_count_is_reported(tmp_path: Path) -> None:
    def equal(estimate: float, n_treated: int) -> bool:
        row: tuple[Any, ...] = (
            "penalty", "pooled", "high", "arrival", estimate, n_treated, 500,
        )  # fmt: skip
        line = recalculate.compare(tmp_path, row)
        assert line is not None
        return bool(line["equal"])

    published = {
        "scope": "pooled",
        "band": "high",
        "role": "arrival",
        "estimate": 2.7838,
        "n_treated": 100,
        "n_control": 500,
    }
    (tmp_path / "penalty.json").write_text(json.dumps([published]), encoding="utf-8")
    assert equal(2.78384, 100)
    assert not equal(2.7840, 100)
    assert not equal(2.78384, 101)
