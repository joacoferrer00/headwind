"""The README states the headline and the second line of the full run verbatim."""

from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from headwind import config

ROOT = Path(__file__).resolve().parents[2]


def test_readme_holds_the_headline_and_the_second_line() -> None:
    path = config.paths("full").site_data / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    assert meta["data_kind"] == "full", "the committed results come from a full run"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    # A block quote or a wrapped paragraph still counts as verbatim text.
    flat = " ".join(readme.replace("\n>", "\n").split())
    for key in ("headline", "second_line"):
        assert " ".join(meta[key].split()) in flat, key


def _row(name: str, **match: str) -> dict[str, Any]:
    path = config.paths("full").site_data / f"{name}.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    found = [row for row in rows if all(row[k] == v for k, v in match.items())]
    assert len(found) == 1, (name, match)
    return dict(found[0])


def _number(value: float, digits: int) -> str:
    """Halves round away from zero, as on the page: 0.745 prints as 0.75."""
    step = Decimal(1).scaleb(-digits)
    return str(Decimal(str(value)).quantize(step, ROUND_HALF_UP))


def _interval(row: dict[str, Any], digits: int) -> str:
    return f"{_number(row['ci_lo'], digits)} to {_number(row['ci_hi'], digits)}"


def _tens(hours: float) -> str:
    return f"{round(hours, -1):,.0f}"


def test_readme_limits_and_scale_follow_the_exports() -> None:
    """The figures that qualify the headline, which no template writes."""

    def wide(test: str) -> dict[str, Any]:
        return _row("sensitivity", test=test, variant="cluster_month")

    def busy(test: str, part: str) -> dict[str, Any]:
        return _row("sensitivity", test=test, variant=f"high_band_{part}")

    def pooled(band: str, role: str) -> dict[str, Any]:
        return _row("penalty", scope="pooled", band=band, role=role)

    def added(variant: str, digits: int = 2) -> str:
        row = _row("sensitivity", test="L", variant=variant)
        return f"{_number(row['estimate'], digits)} ({_interval(row, digits)})"

    era = "high_after_shock_minus_low"
    own_low, own = (
        _row("penalty", scope="l_standardised", band=band, role="placebo")
        for band in ("low", "difference")
    )
    storm = _row("penalty", scope="thunderstorm", band="high", role="departure")
    before, after = busy("P", "before_shock"), busy("P", "after_shock")
    gap = pooled("high", "arrival")
    hours = {
        key: _tens(gap["n_treated"] * gap[key] / 60)
        for key in ("estimate", "ci_lo", "ci_hi")
    }
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    for text in (
        f"they are {_interval(wide('P'), 1)} for the first gap and "
        f"{_interval(wide('L'), 1)} for the difference",
        f"narrowly, at {_number(storm['estimate'], 2)} ({_interval(storm, 2)})",
        f"reads {_number(own_low['estimate'], 2)} ({_interval(own_low, 2)}) in quiet "
        f"months and {_number(own['estimate'], 2)} ({_interval(own, 2)}) as busy minus",
        f"Subtracting it leaves {added('difference_net_of_placebo')}",
        f"the difference is then {added(f'{era}_net_of_placebo')}",
        f"about {hours['estimate']} aircraft-hours in the air "
        f"(95% CI {hours['ci_lo']} to {hours['ci_hi']})",
    ):
        assert text in readme, text

    # The contrasts the README points to, whatever the words around them.
    method = (ROOT / "docs" / "METHODOLOGY.md").read_text(encoding="utf-8")
    for text in (
        f"{before['estimate']:.1f} minutes before",
        f"{after['estimate']:.1f} after",
        added("high_band_before_minus_after", 1),
        added(era, 1),
        _interval(_row("sensitivity", test="L", variant=f"{era}_cluster_month"), 1),
        added(f"{era}_thunderstorm", 1),
        added(f"{era}_low_visibility", 1),
        added("difference_net_of_placebo", 1),
        added(f"{era}_net_of_placebo", 1),
        added("difference_net_of_placebo_thunderstorm", 1),
        added("difference_net_of_placebo_low_visibility", 1),
        added(f"{era}_net_of_placebo_thunderstorm", 1),
        added(f"{era}_net_of_placebo_low_visibility", 1),
    ):
        assert text in method, text


def test_readme_airport_table_follows_the_exports() -> None:
    path = config.paths("full").site_data / "hubs.json"
    hubs = json.loads(path.read_text(encoding="utf-8"))["airports"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name, icao in (("Lisbon", "LPPT"), ("Dublin", "EIDW"), ("Milan", "LIMC")):
        found = next(row for row in hubs if row["icao"] == icao)
        cells = [str(found["n_pooled_days"])]
        for side in ("air", "ground"):
            row = {
                key: found[f"{side}_day_pooled_{key}"]
                for key in ("estimate", "ci_lo", "ci_hi")
            }
            cells.append(f"{_number(row['estimate'], 1)} ({_interval(row, 1)})")
        line = next(x for x in readme.splitlines() if x.startswith(f"| {name}"))
        assert line.endswith(f"| {' | '.join(cells)} |"), line


def test_readme_counts_follow_the_receipts() -> None:
    receipts = config.paths("full").site_receipts
    recalculated, mutations = (
        json.loads((receipts / name).read_text(encoding="utf-8"))
        for name in ("recalculation.json", "mutations.json")
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.count(f"{len(recalculated['rows'])} published gaps") == 2
    assert f"{len(mutations)} rules are broken" in readme
