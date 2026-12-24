"""The committed mutation receipt describes the table that runs today."""

from __future__ import annotations

import json

from headwind import config
from headwind.checks import mutate


def test_receipt_equals_the_table_with_every_mutation_caught() -> None:
    receipt = json.loads(config.mutations_receipt().read_text(encoding="utf-8"))
    assert receipt == mutate.receipt_rows([(entry, True) for entry in mutate.MUTATIONS])
