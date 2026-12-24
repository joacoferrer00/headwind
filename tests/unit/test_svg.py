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
    ledger = [charts.LedgerRow(None, "All together", maybe(), maybe())] + [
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
    groups = [charts.ForestGroup("Busy months minus quiet months", versions, 0.5)] * 3
    drawn = [
        charts.hero(gaps, "t", "d"),
        charts.gap_chart(gaps, "t", "d"),
        charts.ledger(ledger, "t", "d"),
        charts.question_chart(points, "t", "d"),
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
    assert charts.minutes(1.25) == "+1.2"
    assert charts.minutes(-0.3) == "\u22120.3"
    assert charts.minutes(-0.04) == "0.0"
    assert charts.minutes(None) == "n/a"
