"""``headwind recalculate``: the published gaps against one plain SQL query.

``recalculate.sql`` reads the marts and shares no code with the estimator. Every
row it returns is compared with the row of ``site/data`` that publishes it: the
estimate to the four decimals of the export, the counts exactly. The receipt
holds aggregates only, and carries the code hash of the results it was compared
with. Intervals are outside this check.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

from headwind import config

SQL: Final = Path(__file__).with_name("recalculate.sql")
RECEIPT: Final = "recalculation.json"
# Half a unit of the fourth decimal, plus room for the last bits of a float.
TOLERANCE: Final = 0.000051

# Result file -> its keys for the two label columns, the role and both counts.
KEYS: Final[dict[str, tuple[str, ...]]] = {
    "penalty": ("scope", "band", "role"),
    "sensitivity": ("test", "variant"),
    "ground": ("scope", "band"),
}
COUNTS: Final[dict[str, tuple[str, ...]]] = {
    "penalty": ("n_treated", "n_control"),
    "sensitivity": ("n_treated",),
    "ground": ("n_adverse_days", "n_benign_days"),
}


def published_row(site_data: Path, file: str, labels: dict[str, str]) -> dict[str, Any]:
    """The one row of a result file that carries these labels."""
    rows = json.loads((site_data / f"{file}.json").read_text(encoding="utf-8"))
    found = [r for r in rows if all(r[key] == value for key, value in labels.items())]
    if len(found) != 1:
        raise LookupError(f"{file}.json holds {len(found)} rows for {labels}")
    return dict(found[0])


def compare(site_data: Path, row: tuple[Any, ...]) -> dict[str, Any] | None:
    """One line of the receipt, or None when the export publishes no value."""
    file = str(row[0])
    labels = dict(zip(KEYS[file], row[1:4], strict=False))
    published = published_row(site_data, file, labels)
    if published["estimate"] is None:
        return None
    counts = dict(
        zip(COUNTS[file], (int(n) for n in row[5:7] if n is not None), strict=True)
    )
    difference = float(row[4]) - float(published["estimate"])
    return {
        "file": f"{file}.json",
        **labels,
        "published": published["estimate"],
        "recalculated": round(float(row[4]), 6),
        **counts,
        "equal": abs(difference) <= TOLERANCE
        and all(published[key] == value for key, value in counts.items()),
    }


def run(tier: str) -> int:
    paths = config.paths(tier)
    connection = config.connect(tier, read_only=True)
    try:
        found = connection.execute(SQL.read_text(encoding="utf-8")).fetchall()
    finally:
        connection.close()
    rows = [line for row in found if (line := compare(paths.site_data, row))]
    meta = json.loads((paths.site_data / "meta.json").read_text(encoding="utf-8"))
    receipt = {
        "code_hash": meta["code_hash"],
        "tolerance": TOLERANCE,
        "rows": rows,
    }
    paths.site_receipts.mkdir(parents=True, exist_ok=True)
    (paths.site_receipts / RECEIPT).write_text(
        json.dumps(receipt, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    wrong = [line for line in rows if not line["equal"]]
    for line in wrong:
        print(f"recalculate: differs: {line}")
    print(f"recalculate: {len(rows) - len(wrong)} of {len(rows)} figures equal")
    return 1 if wrong or not rows else 0
