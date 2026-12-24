"""Planted truths of the synthetic world that need no flight estimate.

Selection, official recovery, the capture step and the ground delay. Every
expected value is a constant of ``headwind.synth.generate``.
"""

from __future__ import annotations

from typing import Any

import duckdb
import pytest

from headwind.analysis import estimator
from headwind.synth import generate as planted

# Minutes: the tolerance the plan sets for every planted estimate.
TOLERANCE_MINUTES = 0.3
# Capture is planted on the rows of the flight files. The mart counts resolved
# movements, which leaves out the share of rows with an empty endpoint.
CAPTURE_TOLERANCE = 0.05


def test_selection_keeps_the_planted_airports(demo: duckdb.DuckDBPyConnection) -> None:
    rows = demo.execute(
        "select icao, role from main.dim_airport order by rank_eligible"
    ).fetchall()
    assert [icao for icao, role in rows if role == "study"] == list(
        planted.EXPECTED_STUDY
    )
    assert [icao for icao, role in rows if role == "reserve"] == list(
        planted.EXPECTED_RESERVE
    )


def test_selection_excludes_the_two_planted_airports(
    demo: duckdb.DuckDBPyConnection,
) -> None:
    ranked = {
        icao: (role, reason, rank_all)
        for icao, role, reason, rank_all in demo.execute(
            "select icao, role, reason, rank_all from main.int_airports_ranked"
        ).fetchall()
    }
    # The largest airport of the world lies outside the scope countries.
    assert ranked[planted.OUT_OF_SCOPE_HUB] == ("none", "out_of_scope", 1)
    # An airport that opens during 2019 fails the continuity rule.
    role, reason, _ = ranked[planted.LATE_OPENING_HUB]
    assert (role, reason) == ("none", "fails_continuity")
    in_marts = {
        icao for (icao,) in demo.execute("select icao from main.dim_airport").fetchall()
    }
    assert not in_marts & {planted.OUT_OF_SCOPE_HUB, planted.LATE_OPENING_HUB}


def test_official_recovery_is_exact(
    demo: duckdb.DuckDBPyConnection, prereg: dict[str, Any], results: dict[str, Any]
) -> None:
    numerator, denominator = planted.EXACT_RECOVERY_2022
    last, baseline = demo.execute(
        "select sum(official_movements), sum(baseline_movements) "
        "from main.mart_airport_month where icao = ? and year = ?",
        [planted.EXACT_RECOVERY_HUB, prereg["r"]["annual_year"]],
    ).fetchall()[0]
    assert last * denominator == baseline * numerator  # on the integers
    (point,) = [
        point
        for point in results["crossq"]["points"]
        if point["icao"] == planted.EXACT_RECOVERY_HUB
    ]
    assert point["y"] == pytest.approx(numerator / denominator, abs=1e-12)


def test_capture_steps_up_inside_the_baseline_year(
    demo: duckdb.DuckDBPyConnection, prereg: dict[str, Any]
) -> None:
    step = planted.CAPTURE_STEP_FIRST_FULL_DAY.strftime("%Y-%m")
    year_end = f"{prereg['baseline']['year']}-12"
    rows = demo.execute(
        "select year_month, capture_ratio from main.mart_capture_month "
        "where icao = ? and year_month <= ? order by year_month",
        [planted.CAPTURE_STEP_HUB, year_end],
    ).fetchall()
    early = [ratio for month, ratio in rows if month < step]
    late = [ratio for month, ratio in rows if month >= step]
    assert early and late
    for ratio in early:
        assert ratio == pytest.approx(planted.CAPTURE_STEP_EARLY, abs=CAPTURE_TOLERANCE)
    for ratio in late:
        assert ratio == pytest.approx(planted.CAPTURE, abs=CAPTURE_TOLERANCE)


def test_raw_counts_would_overstate_the_months_after_the_step(
    demo: duckdb.DuckDBPyConnection, prereg: dict[str, Any]
) -> None:
    """A baseline built from raw counts puts early 2020 far above the official ratio."""
    year = prereg["baseline"]["year"] + 1
    step_month = planted.CAPTURE_STEP_FIRST_FULL_DAY.month
    rows = demo.execute(
        "select c.month_num, c.ratio_opensky_raw, m.ratio_to_baseline, m.load_band "
        "from main.mart_capture_month as c "
        "inner join main.mart_airport_month as m "
        "on c.icao = m.icao and c.year_month = m.year_month "
        "where c.icao = ? and c.year = ? and c.month_num in (1, 2) "
        "order by c.month_num",
        [planted.CAPTURE_STEP_HUB, year],
    ).fetchall()
    assert [month for month, *_ in rows] == [1, 2]
    assert step_month > 2  # both months compare a full capture with the early one
    inflation = planted.CAPTURE / planted.CAPTURE_STEP_EARLY
    for _, raw, official, band in rows:
        assert raw == pytest.approx(official * inflation, abs=CAPTURE_TOLERANCE)
        assert raw > official + 0.5
        assert band == "high"


def test_capture_is_flat_elsewhere(demo: duckdb.DuckDBPyConnection) -> None:
    rows = demo.execute(
        "select c.icao, sum(c.opensky_movements) / sum(c.official_movements_covered) "
        "from main.mart_capture_month as c "
        "inner join main.dim_airport as a on c.icao = a.icao "
        "where a.role = 'study' and c.icao <> ? group by c.icao",
        [planted.CAPTURE_STEP_HUB],
    ).fetchall()
    assert len(rows) == len(planted.EXPECTED_STUDY) - 1
    for _, ratio in rows:
        assert ratio == pytest.approx(planted.CAPTURE, abs=CAPTURE_TOLERANCE)


def test_no_flight_lands_on_a_gap_day(demo: duckdb.DuckDBPyConnection) -> None:
    days = demo.execute(
        "select distinct event_date from main.mart_flights_at_hub "
        "where hub_role = 'arrival'"
    ).fetchall()
    assert len(days) > 1000
    assert not {day for (day,) in days} & set(planted.GAP_DAYS)


def airport_days(demo: duckdb.DuckDBPyConnection) -> list[tuple[Any, ...]]:
    return demo.execute(
        """
        select
            d.icao || '|' || d.year_month as cell,
            d.iso_year_week,
            d.arrivals,
            d.delay_total_min,
            d.delay_weather_min,
            d.day_class,
            d.delay_regulated
        from main.mart_airport_day as d
        inner join main.dim_airport as a on d.icao = a.icao
        where a.role = 'study' and d.arrivals > 0
        order by cell, d.flight_date
        """
    ).fetchall()


def test_adverse_days_carry_the_planted_weather_delay(
    demo: duckdb.DuckDBPyConnection,
) -> None:
    adverse = [row for row in airport_days(demo) if row[5].startswith("adverse_")]
    assert len(adverse) > 100
    for _, _, arrivals, _, weather_minutes, _, regulated in adverse:
        assert regulated
        assert weather_minutes == planted.GROUND_DELAY_MINUTES_PER_ARRIVAL * arrivals


def test_unregulated_days_are_blank_and_count_as_zero(
    demo: duckdb.DuckDBPyConnection,
) -> None:
    benign = [row for row in airport_days(demo) if row[5] == "benign"]
    blank = [row for row in benign if not row[6]]
    # Most benign days carry no regulation at all: their cells are blank.
    assert len(blank) / len(benign) > 1 - 2 * planted.BASE_DELAY_PROBABILITY
    assert all(row[3] == 0 and row[4] == 0 for row in blank)


def test_ground_delay_estimate_recovers_the_planted_minutes(
    demo: duckdb.DuckDBPyConnection,
) -> None:
    """G: adverse against benign days of the same airport and month, per arrival."""
    rows = [
        row
        for row in airport_days(demo)
        if row[5] == "benign" or row[5].startswith("adverse_")
    ]
    fit = estimator.within_cell(
        [row[3] / row[2] for row in rows],
        [row[5] != "benign" for row in rows],
        [row[0] for row in rows],
        [row[1] for row in rows],
        [row[2] for row in rows],
    )
    assert fit is not None
    assert fit.beta == pytest.approx(
        planted.GROUND_DELAY_MINUTES_PER_ARRIVAL, abs=TOLERANCE_MINUTES
    )
