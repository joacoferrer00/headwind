"""Scales, label placement and the charts under awkward inputs."""

from __future__ import annotations

import random
import re
from typing import Any

import pytest

from headwind.site import charts, svg

CITIES = [
    ("Frankfurt", "FRA"), ("Amsterdam", "AMS"), ("Paris", "CDG"), ("London", "LHR"),
    ("Madrid", "MAD"), ("Munich", "MUC"), ("Barcelona", "BCN"), ("Rome", "FCO"),
    ("London", "LGW"), ("Vienna", "VIE"), ("Zurich", "ZRH"), ("Copenhagen", "CPH"),
    ("Oslo", "OSL"), ("Dublin", "DUB"), ("Ferno (Milan Malpensa)", "MXP"),
    ("Stockholm-Arlanda", "ARN"), ("Brussels", "BRU"), ("Düsseldorf", "DUS"),
    ("Paris-Orly", "ORY"), ("Lisbon", "LIS"),
]  # fmt: skip


def reading(rng: random.Random, low: float = -3, high: float = 8) -> dict[str, Any]:
    estimate = rng.uniform(low, high)
    half = rng.uniform(0.2, 4)
    return {
        "estimate": estimate,
        "ci_lo": estimate - half,
        "ci_hi": estimate + half,
        "n_treated": rng.randint(30, 98765),
        "treated_weeks": rng.randint(2, 208),
    }


def sizes(markup: str) -> list[float]:
    return [float(value) for value in re.findall(r'font-size="([\d.]+)"', markup)]


def test_a_half_rounds_away_from_zero() -> None:
    assert charts.minutes(0.745, places=2) == "+0.75"
    assert charts.minutes(-0.25) == f"{svg.MINUS}0.3"
    assert charts.minutes(2, signed=False) == "2.0"


def test_a_bound_just_below_zero_keeps_its_sign() -> None:
    assert (
        charts.interval({"ci_lo": -0.0092, "ci_hi": 2.73}) == f"{svg.MINUS}0.0 to 2.7"
    )
    assert charts.interval({"ci_lo": 0.0267, "ci_hi": 2.73}) == "0.0 to 2.7"


def test_linear_scale_maps_both_ways() -> None:
    assert svg.Linear(0, 10, 100, 200)(5) == 150
    assert svg.Linear(0, 10, 200, 100)(10) == 100
    with pytest.raises(ValueError, match="positive length"):
        svg.Linear(1, 1, 0, 10)


def test_ticks_are_round_and_inside() -> None:
    assert svg.Linear(-0.7, 5.3, 0, 1).ticks(5) == [0, 2, 4]
    assert svg.Linear(0, 1, 0, 1).ticks(5) == [0, 0.2, 0.4, 0.6, 0.8, 1.0]


def test_linear_covers_the_data_and_zero() -> None:
    scale = svg.linear([2.0, 5.0], 0, 100)
    assert scale.d0 == 0
    assert scale(5.0) < 100


def test_months_scale() -> None:
    scale = svg.Months("2020-01", "2022-12", 0, 35)
    assert scale("2020-01") == 0
    assert scale("2021-01") == 12
    assert scale("2022-12") == 35
    assert scale.years() == ["2020-01", "2021-01", "2022-01"]


def test_wrap_and_fit_respect_the_width() -> None:
    text = "Lenient thresholds (visibility 3,000 m, vicinity thunderstorms count)"
    lines = svg.wrap(text, 160)
    assert " ".join(lines) == text
    assert all(svg.text_width(line) <= 160 for line in lines)
    assert svg.text_width(svg.fit(text, 90)) <= 90


def test_canvas_refuses_overlap_overflow_and_small_text() -> None:
    canvas = svg.Canvas(200, 100)
    canvas.text(10, 20, "first label")
    with pytest.raises(svg.LayoutError, match="overlaps"):
        canvas.text(30, 24, "second")
    with pytest.raises(svg.LayoutError, match="leaves the canvas"):
        canvas.text(180, 60, "too long for this edge")
    with pytest.raises(svg.LayoutError, match="under"):
        canvas.text(10, 60, "tiny", size=10)


def test_text_is_escaped() -> None:
    canvas = svg.Canvas(200, 100)
    canvas.text(10, 20, "<b> & co")
    markup = canvas.render("x", "a < b", "c & d", "wide")
    assert "<b>" not in markup
    assert "a &lt; b" in markup


def test_place_label_moves_away_or_gives_up() -> None:
    canvas = svg.Canvas(300, 200)
    assert canvas.place_label(150, 100, "one", [])
    assert canvas.place_label(152, 101, "two", [])
    assert not canvas.place_label(150, 100, "three", [svg.Box(0, 0, 300, 200)])


def test_leader_keeps_clear_of_text_and_dots() -> None:
    """A label pushed upwards may not draw its leader through another label."""
    near = [svg.Box(120, 70, 180, 130)]  # only places far from the point remain
    free = svg.Canvas(300, 200)
    assert free.place_label(150, 100, "far", near)
    assert free.leaders
    label = free.texts[-1][0]

    blocked = svg.Canvas(300, 200)
    dots = [svg.Box(143, 93, 157, 107)]
    dots += [svg.Box(b.x0 - 1, b.y0 - 1, b.x1 + 1, b.y1 + 1) for b in free.leaders[4:]]
    if blocked.place_label(150, 100, "far", near, dots=dots):
        assert blocked.texts[-1][0] != label
        for part in blocked.leaders:
            assert not any(part.overlaps(dot) for dot in dots[1:])

    # A later label stays off the leader already drawn.
    middle = free.leaders[6]
    assert free.place_label(middle.x0, middle.y0 + 3, "next", [])
    assert not any(free.texts[-1][0].overlaps(part) for part in free.leaders[:13])


def test_flipped_axis_prints_the_opposite_sign() -> None:
    canvas = svg.Canvas(300, 40)
    canvas.tick_labels(svg.Linear(-4, 2, 20, 280), 30, 4, flip=True)
    assert [text for _, text in canvas.texts] == ["4", "2", "0", f"{svg.MINUS}2"]


@pytest.mark.parametrize("seed", range(25))
def test_charts_never_collide(seed: int) -> None:
    """Any collision or overflow raises LayoutError inside the chart functions."""
    rng = random.Random(seed)
    low = rng.choice([-9.0, -3.0, 0.5])
    maybe = lambda: None if rng.random() < 0.15 else reading(rng, low)  # noqa: E731
    names = [
        "Pooled estimate",
        "Thunderstorm",
        "Snow and ice",
        "Low visibility",
        "Strong wind",
    ]
    gaps = [
        charts.GapRow(name, i == 0, i == 4, maybe(), maybe(), maybe())
        for i, name in enumerate(names)
    ]
    pair = [
        charts.HeroRow("Pooled, same routes", band, maybe(), pooled=True)
        for band in ("busy", "quiet", "difference")
    ]
    kinds = [
        charts.HeroRow(name, band, maybe(), descriptive=i == 4)
        for i, name in enumerate(names)
        for band in ("busy", "quiet")
        if i
    ]
    single = charts.HeroRow("Pooled, every route", "busy", maybe(), pooled=True)
    spread = []
    for i, (city, iata) in enumerate(CITIES):
        gap = maybe() or {"estimate": None, "ci_lo": None, "ci_hi": None}
        spread.append(charts.SpreadRow(f"H{i}", f"{city} {iata}", gap, gap["estimate"]))
    ledger = [
        charts.LedgerRow(None, "All, pooled kinds", maybe(), None, "not computed"),
        charts.LedgerRow(None, "All, four kinds", None, maybe(), "not computed"),
    ] + [
        charts.LedgerRow(f"H{i}", f"{city} {iata}", maybe(), maybe())
        for i, (city, iata) in enumerate(CITIES)
    ]
    points = []
    for i, (city, iata) in enumerate(CITIES):
        x, half = rng.gauss(-3, 1), rng.uniform(0.2, 1.5)
        label = f"{city} {iata}"
        points.append(
            charts.QuestionPoint(
                f"H{i}", label, iata, x, x - half, x + half, rng.uniform(0.62, 1.02)
            )
        )
    versions = [
        charts.ForestRow(
            "Lenient thresholds (visibility 3,000 m, vicinity thunderstorms and light snow count)",
            i < 5,
            *(
                (None, None, None)
                if row is None
                else (row["estimate"], row["ci_lo"], row["ci_hi"])
            ),
            is_range=i == 9,
        )
        for i, row in enumerate(maybe() for _ in range(10))
    ]
    groups = [
        charts.ForestGroup(
            "Busy months minus quiet months", versions, 0.5, places=places
        )
        for places in (1, 1, 2)
    ]
    drawn = [
        charts.hero(kinds, "t", "d"),
        charts.hero([single, *pair, *kinds[:6]], "t", "d"),
        charts.spread_chart(spread, "t", "d"),
        charts.gap_chart(gaps, "t", "d"),
        charts.ledger(ledger, "t", "d"),
        charts.question_chart(points, "t", "d", window="2019 to Feb 2020", fitted=True),
        charts.forest(groups, "t", "d"),
    ]
    months = [f"{y}-{m:02}" for y in (2020, 2021, 2022) for m in range(1, 13)]
    for i, (city, iata) in enumerate(CITIES):
        values: list[float | None] = [rng.uniform(0.02, 1.7) for _ in months]
        values[rng.randrange(36)] = None
        panel = charts.RecoveryPanel(
            f"H{i}", city, iata, months, values, values, 1.02, rng.choice(months), 0.04
        )
        drawn.append(
            charts.recovery_panel(panel, charts.recovery_top([panel]), "p", "d")
        )
    for markup in drawn:
        assert min(sizes(markup)) >= svg.MIN_FONT


def test_scatter_names_every_airport_that_has_room() -> None:
    points = [
        charts.QuestionPoint(
            f"H{i}", f"{c} {a}", a, -i, -i - 0.5, -i + 0.5, 0.7 + i / 100
        )
        for i, (c, a) in enumerate(CITIES[:8])
    ]
    markup = charts.question_chart(points, "t", "d")
    for city, iata in CITIES[:8]:
        assert f">{city} {iata}</text>" in markup
        assert f">{iata}</text>" in markup


def test_minutes_have_a_real_minus_and_no_signed_zero() -> None:
    assert charts.minutes(1.25) == "+1.3"
    assert charts.minutes(-0.3) == "\u22120.3"
    assert charts.minutes(-0.04) == "0.0"
    assert charts.minutes(-0.004, places=2) == "0.00"
    assert charts.minutes(0.4651, places=2) == "+0.47"
    assert charts.minutes(None) == "n/a"


def test_a_row_without_a_mark_says_so_on_the_side_with_room() -> None:
    below = {"estimate": -4.0, "ci_lo": -6.0, "ci_hi": -2.0}
    below |= {"n_treated": 900, "treated_weeks": 30}
    thin = {"estimate": None, "ci_lo": None, "ci_hi": None}
    thin |= {"n_treated": 19, "treated_weeks": 8}
    rows = [
        charts.GapRow("Low visibility", False, False, below, thin, None),
        charts.GapRow("Snow and ice", False, True, thin, None, None),
    ]
    opening = charts.hero(
        [
            charts.HeroRow("Low visibility", "busy", below),
            charts.HeroRow("Low visibility", "quiet", thin),
        ],
        "title",
        "desc",
    )
    assert opening.count(f">{charts.TOO_FEW}</text>") == 2
    assert ">19</text>" not in opening
    drawn = charts.gap_chart(rows, "title", "desc")
    assert drawn.count(f">{charts.TOO_FEW}</text>") == 10  # three levels, two widths
    assert ">19</text>" in drawn  # the count that explains the missing mark
    assert "n/a" not in drawn


def test_a_raw_count_above_the_panel_is_cut_and_marked() -> None:
    months = [f"2020-{m:02}" for m in range(1, 13)]
    official: list[float | None] = [0.8] * 12
    raw = [*official[:4], 2.2, 2.3, *official[6:]]
    panel = charts.RecoveryPanel(
        "H0", "Oslo", "OSL", months, official, raw, 0.8, "2020-04", 0.1
    )
    top = charts.recovery_top([panel])
    assert top == pytest.approx(1.05)
    drawn = charts.recovery_panel(panel, top, "p", "d")
    assert drawn.count('class="ghost"') == 2  # the line and one arrowhead


def test_a_check_has_a_rule_on_both_sides_and_names_its_failure() -> None:
    row = charts.ForestRow("Departures", True, 0.9, 0.5, 1.4, fails=True)
    group = charts.ForestGroup("Checks", [row], 0.5, both_sides=True)
    drawn = charts.forest([group], "t", "d")
    assert drawn.count('class="ref"') == 4
    assert drawn.count("fails: +0.9") == 2


def test_forest_keeps_its_threshold_inside_and_drops_an_empty_group() -> None:
    low = charts.ForestRow("Low", True, -4.0, -6.0, -2.0)
    drawn = charts.forest(
        [charts.ForestGroup("Busy", [low], 0.5), charts.ForestGroup("Quiet", [], 0.5)],
        "title",
        "desc",
    )
    rules = re.findall(r'class="ref" d="M([\d.]+) ', drawn)
    assert len(rules) == 2
    assert float(rules[0]) <= 572 and float(rules[1]) <= 334
    assert drawn.count(">Quiet</text>") == 2


def test_a_difference_has_its_own_mark_and_interval() -> None:
    row = {"estimate": 1.53, "ci_lo": 0.91, "ci_hi": 2.12, "n_treated": 47941}
    drawn = charts.hero(
        [charts.HeroRow("Pooled", "difference", row, pooled=True)], "t", "d"
    )
    assert drawn.count('class="d"') == drawn.count('class="w"') == 2
    assert "<circle" not in drawn


def test_rows_over_all_airports_stand_apart_from_the_airports() -> None:
    row = {"estimate": 1.2, "ci_lo": 0.9, "ci_hi": 1.5}
    drawn = charts.ledger(
        [
            charts.LedgerRow(None, "All", row, None, "not computed"),
            charts.LedgerRow("H0", "Oslo OSL", row, row),
        ],
        "t",
        "d",
    )
    assert len(re.findall(r'class="z" d="M0 [\d.]+L(?:740|342) ', drawn)) == 2
    assert drawn.count(">not computed</text>") == 2
    assert charts.TOO_FEW not in drawn
