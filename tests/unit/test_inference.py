"""Variance, intervals, combinations, bootstrap, shrinkage and Fisher intervals."""

from __future__ import annotations

import math

import numpy as np
import pytest

from headwind.analysis import estimator, inference


def _sample(
    seed: int, first_week: int, n_weeks: int, effect: float, n: int = 1500
) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    cell = rng.integers(0, 25, size=n)
    week = first_week + rng.integers(0, n_weeks, size=n)
    treated = rng.random(n) < 0.3
    shock = rng.normal(0.0, 1.5, size=n_weeks)
    y = (
        50.0
        + cell
        + effect * treated
        + shock[week - first_week] * treated
        + rng.normal(0.0, 2.0, size=n)
    )
    return {"y": y, "treated": treated, "cell": cell, "week": week}


def _fit(sample: dict[str, np.ndarray]) -> estimator.Fit:
    result = estimator.within_cell(**sample)
    assert result is not None
    return result


# --- variance and t interval -----------------------------------------------


def test_lag1_correlation_reads_adjacent_clusters_only() -> None:
    # Weeks 1 to 5 in a shuffled order, then a gap, then weeks 9 and 10.
    positions = np.array([3, 1, 2, 5, 4, 10, 9])
    scores = np.array([3.0, 1.0, 2.5, 4.0, 2.0, 7.0, 6.0])
    r, pairs = inference.lag1_correlation(positions, scores)
    first = np.array([1.0, 2.5, 3.0, 2.0, 6.0])
    second = np.array([2.5, 3.0, 2.0, 4.0, 7.0])
    assert pairs == 5  # (5, 9) is no pair
    assert r == pytest.approx(float(np.corrcoef(first, second)[0, 1]))


def test_lag1_correlation_finds_persistence_and_its_absence() -> None:
    rng = np.random.default_rng(5)
    noise = rng.normal(size=400)
    persistent = noise[1:] + noise[:-1]  # a moving average: lag-1 correlation 0.5
    weeks = np.arange(399)
    assert inference.lag1_correlation(weeks, persistent)[0] == pytest.approx(
        0.5, abs=0.1
    )
    assert abs(inference.lag1_correlation(weeks, noise[1:])[0]) < 0.15
    r, pairs = inference.lag1_correlation(
        np.array([1, 2, 3]), np.array([1.0, 2.0, 3.0])
    )
    assert math.isnan(r) and pairs == 2
    r, pairs = inference.lag1_correlation(np.arange(6), np.ones(6))
    assert math.isnan(r) and pairs == 5


def test_cluster_variance_formula() -> None:
    scores = np.array([0.5, -0.25, 0.125, -0.375])
    expected = 4 / 3 * (0.25 + 0.0625 + 0.015625 + 0.140625)
    assert inference.cluster_variance(scores) == pytest.approx(expected)
    assert math.isnan(inference.cluster_variance(np.array([0.3])))


@pytest.mark.parametrize(
    ("df", "expected"),
    [
        (1, 12.706),
        (2, 4.303),
        (5, 2.571),
        (10, 2.228),
        (19, 2.093),
        (30, 2.042),
        (60, 2.000),
        (120, 1.980),
    ],
)
def test_t_quantiles_against_table_values(df: int, expected: float) -> None:
    assert inference.t_quantile(0.95, df) == pytest.approx(expected, abs=5e-4)


def test_t_quantile_at_other_levels() -> None:
    assert inference.t_quantile(0.90, 10) == pytest.approx(1.812, abs=5e-4)
    assert inference.t_quantile(0.99, 10) == pytest.approx(3.169, abs=5e-4)


def test_interval_uses_treated_weeks_for_the_degrees_of_freedom() -> None:
    scores = np.array([0.1, -0.2, 0.05, 0.05, 0.0, 0.0])
    interval = inference.analytic_interval(1.0, scores, treated_weeks=4, level=0.95)
    assert interval is not None
    se = math.sqrt(6 / 5 * float((scores**2).sum()))
    assert interval.df == 3
    assert interval.se == pytest.approx(se)
    assert interval.hi - interval.estimate == pytest.approx(3.182 * se, rel=1e-3)
    assert interval.estimate - interval.lo == pytest.approx(3.182 * se, rel=1e-3)
    assert interval.method == "analytic"


def test_no_interval_under_two_treated_weeks() -> None:
    scores = np.array([0.1, -0.1, 0.0])
    assert inference.analytic_interval(1.0, scores, 1, 0.95) is None
    assert inference.analytic_interval(1.0, np.array([0.0]), 5, 0.95) is None


def test_interval_covers_the_planted_effect() -> None:
    result = _fit(_sample(1, 202001, 40, effect=2.0))
    interval = inference.fit_interval(result, 0.95)
    assert interval is not None
    assert interval.lo < 2.0 < interval.hi
    assert 0.0 < interval.se < 1.0


# --- linear combinations ---------------------------------------------------


def _direct(
    terms: list[estimator.Fit], coefficients: list[float]
) -> tuple[float, float, int]:
    """Combined variance with one dictionary of weeks, written out by hand."""
    combined: dict[int, float] = {}
    for term, a in zip(terms, coefficients, strict=True):
        for week, score in zip(term.weeks, term.scores, strict=True):
            combined[int(week)] = combined.get(int(week), 0.0) + a * float(score)
    weeks = len(combined)
    variance = weeks / (weeks - 1) * sum(value**2 for value in combined.values())
    theta = sum(a * term.beta for term, a in zip(terms, coefficients, strict=True))
    return theta, variance, weeks


def test_combination_variance_with_overlapping_weeks() -> None:
    # Weeks 202001..202030 and 202016..202045: 15 shared weeks.
    high = _fit(_sample(21, 202001, 30, effect=4.0))
    low = _fit(_sample(22, 202016, 30, effect=1.0))
    combination = inference.combine([high, low], [1.0, -1.0])
    theta, variance, weeks = _direct([high, low], [1.0, -1.0])

    assert len(np.intersect1d(high.weeks, low.weeks)) == 15
    assert len(combination.weeks) == weeks == 45
    assert combination.estimate == pytest.approx(theta)
    assert combination.estimate == pytest.approx(high.beta - low.beta)
    assert inference.cluster_variance(combination.scores) == pytest.approx(
        variance, rel=1e-12
    )
    assert combination.treated_weeks == min(high.treated_weeks, low.treated_weeks)

    # The shortcut that treats the two bands as independent gives another number.
    naive = inference.cluster_variance(high.scores) + inference.cluster_variance(
        low.scores
    )
    assert not math.isclose(naive, variance, rel_tol=1e-3)


def test_combination_of_shared_weeks_keeps_the_covariance() -> None:
    """Two terms fed by the same weeks: the scores add before squaring."""
    first = _fit(_sample(31, 202001, 20, effect=2.0))
    second = _fit(_sample(32, 202001, 20, effect=2.0))
    combination = inference.combine([first, second], [0.4, 0.6])
    expected = 20 / 19 * float(((0.4 * first.scores + 0.6 * second.scores) ** 2).sum())
    assert list(first.weeks) == list(second.weeks)
    assert inference.cluster_variance(combination.scores) == pytest.approx(expected)


def test_single_term_combination_is_the_fit() -> None:
    result = _fit(_sample(41, 202001, 25, effect=1.0))
    combination = inference.combine([result], [1.0])
    assert combination.estimate == result.beta
    assert inference.cluster_variance(combination.scores) == pytest.approx(
        inference.cluster_variance(result.scores)
    )
    weighted = inference.combine([result, result], [0.25, 0.75])
    assert weighted.estimate == pytest.approx(result.beta)
    assert weighted.scores == pytest.approx(result.scores)


def test_four_term_standardised_difference() -> None:
    """D = sum_k w_k (beta_k,high - beta_k,low) over four overlapping terms."""
    terms = [
        _fit(_sample(51, 202001, 30, effect=4.0)),
        _fit(_sample(52, 202020, 30, effect=1.0)),
        _fit(_sample(53, 202005, 30, effect=2.0)),
        _fit(_sample(54, 202025, 30, effect=2.0)),
    ]
    coefficients = [0.8, -0.8, 0.2, -0.2]
    combination = inference.combine(terms, coefficients)
    theta, variance, weeks = _direct(terms, coefficients)
    assert combination.estimate == pytest.approx(theta)
    assert len(combination.weeks) == weeks
    assert inference.cluster_variance(combination.scores) == pytest.approx(variance)
    interval = inference.analytic_interval(
        combination.estimate, combination.scores, combination.treated_weeks, 0.95
    )
    assert interval is not None
    assert interval.df == min(term.treated_weeks for term in terms) - 1
    assert interval.lo < 0.8 * 3.0 + 0.2 * 0.0 < interval.hi


def test_combine_rejects_mismatched_input() -> None:
    result = _fit(_sample(41, 202001, 25, effect=1.0))
    with pytest.raises(ValueError):
        inference.combine([result], [1.0, 2.0])
    with pytest.raises(ValueError):
        inference.combine([], [])


# --- bootstrap -------------------------------------------------------------


def test_bootstrap_is_seeded_and_close_to_the_analytic_interval() -> None:
    sample = _sample(61, 202001, 40, effect=2.0, n=3000)
    table = estimator.cell_weeks(**sample)
    result = estimator.fit(table)
    assert result is not None
    analytic = inference.fit_interval(result, 0.95)
    assert analytic is not None

    draws = inference.week_bootstrap([table], [1.0], draws=300, seed=20261224)
    again = inference.week_bootstrap([table], [1.0], draws=300, seed=20261224)
    other = inference.week_bootstrap([table], [1.0], draws=300, seed=1)
    assert np.array_equal(draws, again)
    assert not np.array_equal(draws, other)

    lo, hi = inference.percentile_interval(draws, 0.95)
    assert lo < result.beta < hi
    assert (hi - lo) == pytest.approx(analytic.hi - analytic.lo, rel=0.35)
    assert float(draws.std(ddof=1)) == pytest.approx(analytic.se, rel=0.35)


def test_bootstrap_applies_one_draw_to_every_term() -> None:
    """A term minus itself is exactly zero in every draw."""
    table = estimator.cell_weeks(**_sample(62, 202001, 30, effect=2.0))
    draws = inference.week_bootstrap([table, table], [1.0, -1.0], draws=50, seed=3)
    assert np.allclose(draws, 0.0, atol=1e-12)


def test_bootstrap_of_a_difference_over_overlapping_weeks() -> None:
    high = estimator.cell_weeks(**_sample(21, 202001, 30, effect=4.0))
    low = estimator.cell_weeks(**_sample(22, 202016, 30, effect=1.0))
    draws = inference.week_bootstrap([high, low], [1.0, -1.0], draws=300, seed=7)
    lo, hi = inference.percentile_interval(draws, 0.95)
    assert lo < 3.0 < hi
    assert not np.isnan(draws).any()


def test_percentile_interval_skips_nan_draws() -> None:
    draws = np.array([np.nan, *np.arange(101.0)])
    assert inference.percentile_interval(draws, 0.90) == pytest.approx((5.0, 95.0))
    lo, hi = inference.percentile_interval(np.array([np.nan]), 0.95)
    assert math.isnan(lo) and math.isnan(hi)


def test_the_wider_interval_decides() -> None:
    analytic = inference.Interval(1.0, 0.2, 0.6, 1.4, 30, "analytic")
    wider = inference.wider_interval(analytic, 0.5, 1.45)
    assert (wider.lo, wider.hi, wider.method) == (0.5, 1.45, "bootstrap")
    assert (wider.estimate, wider.se, wider.df) == (1.0, 0.2, 30)
    assert inference.wider_interval(analytic, 0.7, 1.3) is analytic


# --- shrinkage -------------------------------------------------------------


def test_shrinkage_by_hand() -> None:
    estimates = np.array([1.0, 2.0, 3.0, 6.0])
    ses = np.array([1.0, 1.0, 1.0, 1.0])
    result = inference.shrink(estimates, ses)
    spread = float(np.var(estimates, ddof=1))  # 14 / 3
    assert result.mean == pytest.approx(3.0)
    assert result.tau2 == pytest.approx(spread - 1.0)
    assert result.reliability == pytest.approx(1.0 - 1.0 / spread)
    factor = (spread - 1.0) / spread
    assert result.shrunk == pytest.approx(3.0 + factor * (estimates - 3.0))


def test_noisier_estimates_shrink_more() -> None:
    result = inference.shrink(
        np.array([0.0, 4.0, 4.0, 0.0]), np.array([0.5, 0.5, 2.0, 2.0])
    )
    assert abs(result.shrunk[2] - result.mean) < abs(result.shrunk[1] - result.mean)


def test_noise_above_spread_gives_no_ranking() -> None:
    result = inference.shrink(np.array([1.0, 1.2, 0.9]), np.array([1.0, 1.0, 1.0]))
    assert result.tau2 == 0.0
    assert result.reliability < 0.5
    assert result.shrunk == pytest.approx([result.mean] * 3)


def test_shrinkage_edge_cases() -> None:
    one = inference.shrink(np.array([2.0]), np.array([0.3]))
    assert math.isnan(one.reliability)
    assert one.shrunk == pytest.approx([2.0])
    equal = inference.shrink(np.array([2.0, 2.0]), np.array([0.3, 0.3]))
    assert math.isnan(equal.reliability)
    none = inference.shrink(np.array([]), np.array([]))
    assert math.isnan(none.mean) and len(none.shrunk) == 0


# --- Fisher interval -------------------------------------------------------


def test_fisher_interval_values() -> None:
    lo, hi = inference.fisher_interval(0.3, 20, 0.95)
    half = 1.959964 / math.sqrt(17)
    assert lo == pytest.approx(math.tanh(math.atanh(0.3) - half), abs=1e-6)
    assert hi == pytest.approx(math.tanh(math.atanh(0.3) + half), abs=1e-6)
    assert (lo, hi) == pytest.approx((-0.164, 0.655), abs=2e-3)


def test_a_no_is_out_of_reach_at_twenty_airports() -> None:
    """At n = 20 the 90% interval of r = 0 is wider than -0.3 to 0.3."""
    lo, hi = inference.fisher_interval(0.0, 20, 0.90)
    assert lo < -0.3 and hi > 0.3
    lo, hi = inference.fisher_interval(0.0, 43, 0.90)
    assert -0.3 < lo and hi < 0.3


def test_fisher_interval_needs_four_points_and_an_open_r() -> None:
    assert all(math.isnan(v) for v in inference.fisher_interval(0.5, 3, 0.95))
    assert all(math.isnan(v) for v in inference.fisher_interval(1.0, 20, 0.95))
