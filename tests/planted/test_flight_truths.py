"""Planted truths of the synthetic world that the flight analysis must recover.

Expected minutes are the constants of ``headwind.synth.generate``. The
tolerance is the one the plan sets for every planted estimate.
"""

from __future__ import annotations

from typing import Any

import duckdb
import numpy as np
import pytest

from headwind.analysis import estimator, flights
from headwind.synth import generate as planted

TOLERANCE_MINUTES = 0.3
EFFECT = planted.AIR_EFFECT_MINUTES
# The classes the world plants with enough weeks to pool.
POOLED = ("thunderstorm", "low_visibility")
# Thunderstorm share of the treated arrivals, by load band: the class-mix skew.
STORM_SHARE = {"high": 0.20, "low": 0.80}
STORM_SHARE_TOLERANCE = 0.05
# Naive difference at the trap airport: long-haul flights land in the fog hours.
TRAP_NAIVE_MINUTES = 8.0


def gap(
    results: dict[str, Any], scope: str, band: str, role: str = "arrival"
) -> dict[str, Any]:
    (row,) = [
        row
        for row in results["gaps"]
        if (row["scope"], row["band"], row["role"]) == (scope, band, role)
    ]
    assert row["estimable"], (scope, band, role, row["reason"])
    return row


def class_row(results: dict[str, Any], name: str) -> dict[str, Any]:
    (row,) = [row for row in results["l"]["class_rows"] if row["class"] == name]
    return row


def test_analysis_runs_on_the_planted_study_airports(results: dict[str, Any]) -> None:
    assert results["specification"]["study_airports"] == sorted(planted.EXPECTED_STUDY)
    assert results["specification"]["reserve_airports"] == sorted(
        planted.EXPECTED_RESERVE
    )


# --- eligibility: the frozen class set ---------------------------------------


def test_frozen_class_set_is_the_two_planted_classes(results: dict[str, Any]) -> None:
    assert sorted(results["eligible_classes"]) == sorted(POOLED)
    for name in POOLED:
        assert all(results["eligibility"][name]["passes"].values())


def test_snow_stays_descriptive(
    results: dict[str, Any], prereg: dict[str, Any]
) -> None:
    snow = results["eligibility"]["snow_ice"]
    assert 0 < snow["treated_weeks"] < prereg["eligibility"]["treated_weeks"]
    assert not snow["passes"]["treated_weeks"]
    assert not snow["eligible"]
    assert "snow_ice" not in results["l"]["classes"]
    # The pooled estimate holds no snow arrival: its treated flights are those
    # of the two pooled classes.
    counts = results["counts"]["by_band"]["high"]
    assert counts["snow_ice"] > 0
    assert results["p"]["n_treated"] <= sum(counts[name] for name in POOLED)


def test_strong_wind_is_never_pooled(results: dict[str, Any]) -> None:
    wind = results["eligibility"]["strong_wind"]
    assert not wind["candidate"] and not wind["eligible"]


# --- the planted gaps --------------------------------------------------------


@pytest.mark.parametrize("band", planted.BANDS)
def test_low_visibility_gap(results: dict[str, Any], band: str) -> None:
    assert gap(results, "low_visibility", band)["estimate"] == pytest.approx(
        EFFECT["low_visibility"][band], abs=TOLERANCE_MINUTES
    )


@pytest.mark.parametrize("band", planted.BANDS)
def test_thunderstorm_gap(results: dict[str, Any], band: str) -> None:
    assert gap(results, "thunderstorm", band)["estimate"] == pytest.approx(
        EFFECT["thunderstorm"][band], abs=TOLERANCE_MINUTES
    )


def clear_day_rows(
    demo: duckdb.DuckDBPyConnection, exposures: tuple[str, ...]
) -> list[tuple[Any, ...]]:
    """High-load arrivals at the study airports, by exposure, no adverse-day benign."""
    listed = ", ".join(f"'{name}'" for name in exposures)
    return demo.execute(
        f"""
        select
            f.tracked_minutes_wins,
            f.exposure_primary,
            f.route_key || '|' || f.year_month || '|' || f.block_6h as cell,
            f.iso_year_week
        from main.mart_flights_at_hub as f
        where f.hub_role = 'arrival' and f.hub_airport_role = 'study'
            and f.load_band = 'high' and f.exposure_primary in ({listed})
            and (f.exposure_primary = 'low_visibility' or f.hub_day_adverse_hours = 0)
        order by cell, f.iso_year_week, f.tracked_minutes_wins
        """
    ).fetchall()


def test_marginal_hours_carry_their_own_minute(demo: duckdb.DuckDBPyConnection) -> None:
    rows = clear_day_rows(demo, ("benign", "marginal"))
    fit = estimator.within_cell(
        [row[0] for row in rows],
        [row[1] == "marginal" for row in rows],
        [row[2] for row in rows],
        [row[3] for row in rows],
    )
    assert fit is not None
    assert fit.beta == pytest.approx(EFFECT["marginal"]["high"], abs=TOLERANCE_MINUTES)


def test_folding_marginal_into_the_control_would_miss_the_planted_gap(
    demo: duckdb.DuckDBPyConnection,
) -> None:
    """Why marginal exposure is left out of both sides."""
    rows = clear_day_rows(demo, ("benign", "marginal", "low_visibility"))
    fit = estimator.within_cell(
        [row[0] for row in rows],
        [row[1] == "low_visibility" for row in rows],
        [row[2] for row in rows],
        [row[3] for row in rows],
    )
    assert fit is not None
    assert fit.beta < EFFECT["low_visibility"]["high"] - TOLERANCE_MINUTES


# --- the class-mix trap ------------------------------------------------------


def test_class_mix_is_skewed_between_the_bands(results: dict[str, Any]) -> None:
    for band, share in STORM_SHARE.items():
        counts = results["counts"]["by_band"][band]
        storm = counts["thunderstorm"] / sum(counts[name] for name in POOLED)
        assert storm == pytest.approx(share, abs=STORM_SHARE_TOLERANCE)


def planted_difference(name: str) -> float:
    return EFFECT[name]["high"] - EFFECT[name]["low"]


def test_class_differences(results: dict[str, Any]) -> None:
    assert sorted(results["l"]["classes"]) == sorted(POOLED)
    for name in POOLED:
        row = class_row(results, name)
        assert row["participates"]
        assert row["difference"]["estimate"] == pytest.approx(
            planted_difference(name), abs=TOLERANCE_MINUTES
        )
    # The two values of the plan: low visibility costs 3 minutes less in quiet
    # months, a thunderstorm costs the same.
    assert planted_difference("low_visibility") == 3.0
    assert planted_difference("thunderstorm") == 0.0


def test_standardised_difference_is_the_weighted_class_difference(
    results: dict[str, Any],
) -> None:
    out = results["l"]
    weights = out["weights"]
    assert sum(weights.values()) == pytest.approx(1.0)
    target = sum(weights[name] * planted_difference(name) for name in POOLED)
    assert out["difference"]["estimate"] == pytest.approx(target, abs=TOLERANCE_MINUTES)
    assert out["high"]["estimate"] - out["low"]["estimate"] == pytest.approx(
        out["difference"]["estimate"], abs=1e-9
    )
    # Fog dominates the treated arrivals of the busy months.
    assert weights["low_visibility"] > weights["thunderstorm"]


def test_pooled_band_difference_is_off_because_of_the_class_mix(
    results: dict[str, Any],
) -> None:
    """The comparison the plan rejects: pooled high minus pooled low."""
    pooled = (
        gap(results, "pooled", "high")["estimate"]
        - gap(results, "pooled", "low")["estimate"]
    )
    weights = results["l"]["weights"]
    target = sum(weights[name] * planted_difference(name) for name in POOLED)
    assert abs(pooled - target) > TOLERANCE_MINUTES
    assert abs(pooled - results["l"]["difference"]["estimate"]) > TOLERANCE_MINUTES


# --- placebo and departures --------------------------------------------------


def test_placebo_passes_the_equivalence_gate(
    results: dict[str, Any], prereg: dict[str, Any]
) -> None:
    placebo = results["placebo"]
    bound = prereg["placebo"]["bound"]
    assert placebo["estimable"]
    assert -bound <= placebo["ci_lo"] and placebo["ci_hi"] <= bound
    assert (
        results["p"]["estimate"] - placebo["estimate"]
        >= prereg["placebo"]["min_margin"]
    )
    assert placebo["passes"]
    assert placebo["estimate"] == pytest.approx(0.0, abs=TOLERANCE_MINUTES)


def test_departure_check_stays_under_its_bound(
    results: dict[str, Any], prereg: dict[str, Any]
) -> None:
    bound = prereg["eligibility"]["wind_check"]
    for name in POOLED:
        check = results["eligibility"][name]["departure"]
        assert check["estimable"]
        assert abs(check["estimate"]) < bound
        assert results["eligibility"][name]["passes"]["wind"]
    assert abs(gap(results, "pooled", "high", "departure")["estimate"]) < bound


def test_placebo_is_null_in_every_band(results: dict[str, Any]) -> None:
    """Weather of a week later moves nothing in the planted world, busy or quiet."""
    bands = results["placebo_bands"]
    assert sorted(bands) == ["difference", "low", "mid"]
    for name, found in bands.items():
        assert found["estimable"], name
        assert found["estimate"] == pytest.approx(0.0, abs=TOLERANCE_MINUTES), name
        assert found["ci_lo"] <= 0.0 <= found["ci_hi"], name


# --- readings added after the first full run ---------------------------------


def variant(results: dict[str, Any], name: str, test: str) -> dict[str, Any]:
    (row,) = [
        row
        for row in results["variants"]
        if (row["variant"], row["test"]) == (name, test)
    ]
    return row


def test_wider_clusters_keep_the_estimate_and_its_sign(results: dict[str, Any]) -> None:
    """The planted noise is independent between weeks: a wider cluster changes

    the interval a little and the estimate not at all.
    """
    for name, _ in flights.CLUSTERS:
        for test, registered in (
            ("P", results["p"]),
            ("L", results["l"]["difference"]),
        ):
            row = variant(results, name, test)
            assert not row["registered"]
            assert row["estimate"] == pytest.approx(registered["estimate"], abs=1e-9)
            assert row["ci_lo"] > 0
            assert row["treated_weeks"] < registered["treated_weeks"]
    assert abs(results["clustering"]["week_lag1_r"]) < 0.2


def test_the_busy_month_gap_is_the_same_before_and_after_the_shock(
    results: dict[str, Any],
) -> None:
    """The world plants one gap per class and band, whatever the year."""
    for name in (flights.PERIOD_BEFORE, flights.PERIOD_AFTER):
        row = variant(results, name, "P")
        assert row["estimate"] == pytest.approx(
            results["p"]["estimate"], abs=TOLERANCE_MINUTES
        )
    difference = variant(results, flights.PERIOD_DIFFERENCE, "L")
    assert difference["estimate"] == pytest.approx(0.0, abs=TOLERANCE_MINUTES)
    assert difference["ci_lo"] <= 0.0 <= difference["ci_hi"]


def test_same_era_and_net_contrasts_recover_the_planted_difference(
    results: dict[str, Any],
) -> None:
    """The world plants one gap per class and band and no week-later pattern.

    Each busy period against the quiet months, and D minus its placebo, read the
    planted difference at the weights of L.
    """
    weights = results["l"]["weights"]
    planted = sum(weights[name] * planted_difference(name) for name in POOLED)
    placebo = results["placebo_l"]["difference"]
    assert placebo["ci_lo"] <= 0.0 <= placebo["ci_hi"]
    for name in (flights.BEFORE_LOW, flights.SAME_ERA, flights.NET_OF_PLACEBO):
        row = variant(results, name, "L")
        assert not row["registered"]
        assert row["estimate"] == pytest.approx(planted, abs=TOLERANCE_MINUTES), name
        assert row["ci_lo"] > 0, name
    same_era = variant(results, flights.SAME_ERA, "L")
    by_month = variant(results, flights.SAME_ERA_MONTH, "L")
    assert by_month["estimate"] == pytest.approx(same_era["estimate"], abs=1e-9)
    assert by_month["treated_weeks"] < same_era["treated_weeks"]


def test_net_of_placebo_per_class_recovers_each_planted_difference(
    results: dict[str, Any],
) -> None:
    for name in POOLED:
        row = variant(results, f"{flights.NET_OF_PLACEBO}_{name}", "L")
        assert row["estimate"] == pytest.approx(
            planted_difference(name), abs=TOLERANCE_MINUTES
        ), name


def test_minutes_are_clipped_to_the_percentiles_of_the_route(
    demo: duckdb.DuckDBPyConnection, prereg: dict[str, Any]
) -> None:
    """The outcome of every estimate, recomputed with numpy from the raw minutes."""
    rows = demo.execute(
        """
        select route_key, flight_id, tracked_minutes, tracked_minutes_wins
        from main.mart_flights_at_hub
        qualify row_number() over (partition by flight_id order by hub_role) = 1
        """
    ).fetchnumpy()
    raw, clipped = rows["tracked_minutes"], rows["tracked_minutes_wins"]
    _, route = np.unique(rows["route_key"].astype(str), return_inverse=True)
    order = np.argsort(route, kind="stable")
    expected = np.empty(len(raw))
    percentiles = [
        prereg["design"][f"winsor_{end}_percentile"] for end in ("lower", "upper")
    ]
    for flown in np.split(order, np.flatnonzero(np.diff(route[order])) + 1):
        expected[flown] = np.clip(raw[flown], *np.percentile(raw[flown], percentiles))
    np.testing.assert_allclose(clipped, expected, atol=1e-6)
    assert (np.abs(clipped - raw) > 1e-6).any()  # the rule moves some flights


def test_airport_gaps_standardised_by_class_recover_the_planted_gap(
    results: dict[str, Any],
) -> None:
    """Every study airport carries the same planted gaps, so its gap at the

    class weights of L is the weighted planted gap of the busy months.
    """
    summary = results["h"]["standardised"]
    weights = summary["weights"]
    assert weights == results["l"]["weights"]
    target = sum(weights[name] * EFFECT[name]["high"] for name in POOLED)
    read = 0
    for row in results["airports"]:
        found = row["penalty_standardised"]
        if row["icao"] in planted.EXPECTED_STUDY and found["publishable"]:
            assert found["estimate"] == pytest.approx(target, abs=TOLERANCE_MINUTES)
            read += 1
    assert read == summary["n_airports"] >= 3
    # The trap airport has no planted gap in either class.
    (trap,) = [row for row in results["airports"] if row["icao"] == planted.TRAP_HUB]
    assert trap["penalty_standardised"]["estimate"] == pytest.approx(
        0.0, abs=TOLERANCE_MINUTES
    )


# --- the composition trap ----------------------------------------------------


def test_composition_trap(
    demo: duckdb.DuckDBPyConnection, prereg: dict[str, Any]
) -> None:
    """Long-haul arrivals bank in the fog hours of one airport; no true effect.

    The plain difference of means is large. The estimator, which compares
    inside route x month x block, returns about zero.
    """
    naive = demo.execute(
        """
        select
            avg(tracked_minutes_wins) filter (where exposure_primary = 'low_visibility')
            - avg(tracked_minutes_wins) filter (where exposure_primary = 'benign')
        from main.mart_flights_at_hub
        where hub_role = 'arrival' and hub_icao = ?
            and (exposure_primary = 'low_visibility'
                or (exposure_primary = 'benign' and hub_day_adverse_hours = 0))
        """,
        [planted.TRAP_HUB],
    ).fetchall()[0][0]
    assert naive > TRAP_NAIVE_MINUTES

    hubs = [icao for icao, _ in demo.execute(flights.HUBS_SQL).fetchall()]
    code = list(prereg["weather"]["adverse_classes"]).index("low_visibility") + 1
    panel = flights.load_panel(demo, prereg, flights.Sample())
    at_trap = np.asarray(panel.hub == hubs.index(planted.TRAP_HUB))
    found = flights.term(panel, [code], at_trap)
    assert found is not None
    assert found.fit.n_treated >= 30
    assert found.fit.beta == pytest.approx(0.0, abs=TOLERANCE_MINUTES)


def test_trap_airport_is_outside_the_study_estimates(results: dict[str, Any]) -> None:
    assert planted.TRAP_HUB in planted.EXPECTED_RESERVE
    (trap,) = [row for row in results["airports"] if row["icao"] == planted.TRAP_HUB]
    assert trap["penalty"]["estimate"] == pytest.approx(0.0, abs=TOLERANCE_MINUTES)
    (top25,) = [
        row
        for row in results["variants"]
        if (row["variant"], row["test"]) == ("top25", "P")
    ]
    assert top25["estimate"] < results["p"]["estimate"]


# --- verdicts ----------------------------------------------------------------


def test_verdicts_of_the_planted_world(
    results: dict[str, Any], prereg: dict[str, Any]
) -> None:
    verdict = results["verdicts"]
    assert (verdict["p"], verdict["p_reason"]) == ("yes", None)
    assert verdict["n_holding_p"] >= prereg["p"]["alternatives_required"]
    assert verdict["l"] == "yes"
    # Six study airports, under the registered minimum for the cross-airport test.
    assert len(planted.EXPECTED_STUDY) < prereg["crossq"]["min_airports"]
    assert verdict["q"] == "not_assessable"
    assert results["p"]["bootstrap_draws"] > 0
    assert results["p"]["ci_lo"] > 0
