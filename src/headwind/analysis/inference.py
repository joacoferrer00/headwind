"""Uncertainty for the within-cell estimates: arrays in, numbers out.

- Cluster-robust variance by week: ``V = G / (G - 1) * sum_g(psi_g^2)``.
- t interval with degrees of freedom from treated weeks.
- Correlation between the scores of adjacent clusters, the check on the
  assumption that clusters are independent.
- Linear combinations of estimates: the per-week scores of all terms are
  combined over the union of their weeks before the variance is taken, because
  one week can feed several terms.
- Week bootstrap: weeks resampled with replacement, every term recomputed at
  cell level with the same draw.
- Shrinkage and reliability across per-airport estimates.
- Fisher interval for a correlation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy import stats

from headwind.analysis.estimator import CellWeeks, Fit, beta_with_week_counts

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]


@dataclass(frozen=True)
class Combination:
    """A linear combination of estimates with its combined per-week scores."""

    estimate: float
    weeks: IntArray  # union of the weeks of every term, sorted
    scores: FloatArray  # sum_j(a_j * psi_{g,j}), zero where a term has no unit
    treated_weeks: int  # the smallest treated-week count among the terms


@dataclass(frozen=True)
class Interval:
    """An estimate with its standard error and interval."""

    estimate: float
    se: float
    lo: float
    hi: float
    df: int
    method: str  # "analytic" or "bootstrap"


@dataclass(frozen=True)
class Shrinkage:
    """Per-airport estimates pulled toward their mean."""

    mean: float
    tau2: float
    reliability: float  # NaN when it cannot be computed
    shrunk: FloatArray


def cluster_variance(scores: ArrayLike) -> float:
    """``G / (G - 1) * sum(psi_g^2)`` over the G per-week scores. NaN when G < 2."""
    psi = np.asarray(scores, dtype=np.float64)
    weeks = len(psi)
    if weeks < 2:
        return float("nan")
    return weeks / (weeks - 1) * float((psi**2).sum())


def lag1_correlation(positions: ArrayLike, scores: ArrayLike) -> tuple[float, int]:
    """Correlation between the scores of adjacent clusters, with the number of pairs.

    ``positions`` numbers the clusters on a line (consecutive weeks differ by
    one); two clusters are adjacent when their positions differ by one. The
    variance formula above treats the clusters as independent, so a value well
    above zero says that the interval is too narrow. NaN under three pairs or
    when one side of the pairs does not vary.
    """
    place = np.asarray(positions, dtype=np.int64)
    psi = np.asarray(scores, dtype=np.float64)
    order = np.argsort(place, kind="stable")
    place, psi = place[order], psi[order]
    adjacent = np.diff(place) == 1
    first, second = psi[:-1][adjacent], psi[1:][adjacent]
    pairs = int(adjacent.sum())
    if pairs < 3 or float(np.ptp(first)) == 0.0 or float(np.ptp(second)) == 0.0:
        return float("nan"), pairs
    return float(np.corrcoef(first, second)[0, 1]), pairs


def t_quantile(level: float, df: int) -> float:
    """Two-sided t quantile: ``t(1 - (1 - level) / 2, df)``."""
    return float(stats.t.ppf(1.0 - (1.0 - level) / 2.0, df))


def analytic_interval(
    estimate: float, scores: ArrayLike, treated_weeks: int, level: float
) -> Interval | None:
    """``estimate +/- t(level, treated_weeks - 1) * sqrt(V)``.

    Returns None when there are fewer than 2 treated weeks (no degree of
    freedom) or fewer than 2 weeks.
    """
    df = treated_weeks - 1
    variance = cluster_variance(scores)
    if df < 1 or np.isnan(variance):
        return None
    se = float(np.sqrt(variance))
    half = t_quantile(level, df) * se
    return Interval(estimate, se, estimate - half, estimate + half, df, "analytic")


def fit_interval(result: Fit, level: float) -> Interval | None:
    """The analytic interval of one fit."""
    return analytic_interval(result.beta, result.scores, result.treated_weeks, level)


def combine(terms: Sequence[Fit], coefficients: Sequence[float]) -> Combination:
    """``theta = sum_j(a_j * beta_j)`` with scores combined over the union of weeks.

    A term contributes zero to a week in which it has no unit. Nothing here
    assumes that two terms use different weeks.
    """
    if len(terms) != len(coefficients) or not terms:
        raise ValueError("one coefficient per term, at least one term")
    weeks = np.unique(np.concatenate([term.weeks for term in terms]))
    scores = np.zeros(len(weeks), dtype=np.float64)
    estimate = 0.0
    for term, coefficient in zip(terms, coefficients, strict=True):
        scores[np.searchsorted(weeks, term.weeks)] += coefficient * term.scores
        estimate += coefficient * term.beta
    return Combination(
        estimate=estimate,
        weeks=weeks.astype(np.int64),
        scores=scores,
        treated_weeks=min(term.treated_weeks for term in terms),
    )


def week_bootstrap(
    tables: Sequence[CellWeeks],
    coefficients: Sequence[float],
    draws: int,
    seed: int,
) -> FloatArray:
    """Bootstrap draws of ``sum_j(a_j * beta_j)``, resampling weeks.

    Each draw takes as many weeks as the union of the tables holds, with
    replacement, and applies the same draw to every table. A draw in which a
    term has no contributing cell is NaN.
    """
    if len(tables) != len(coefficients) or not tables:
        raise ValueError("one coefficient per table, at least one table")
    weeks = np.unique(np.concatenate([table.week for table in tables]))
    # The place of every row's week, computed once per table for all draws.
    positions = [np.searchsorted(weeks, table.week) for table in tables]
    rng = np.random.default_rng(seed)
    out = np.empty(draws, dtype=np.float64)
    for draw in range(draws):
        counts = np.bincount(
            rng.integers(0, len(weeks), size=len(weeks)), minlength=len(weeks)
        )
        out[draw] = sum(
            coefficient * beta_with_week_counts(table, weeks, counts, where)
            for table, coefficient, where in zip(
                tables, coefficients, positions, strict=True
            )
        )
    return out


def percentile_interval(draws: ArrayLike, level: float) -> tuple[float, float]:
    """Percentile interval of the bootstrap draws, NaN draws left out."""
    values = np.asarray(draws, dtype=np.float64)
    values = values[~np.isnan(values)]
    if len(values) == 0:
        return float("nan"), float("nan")
    tail = (1.0 - level) / 2.0 * 100.0
    lo, hi = np.percentile(values, [tail, 100.0 - tail])
    return float(lo), float(hi)


def wider_interval(analytic: Interval, boot_lo: float, boot_hi: float) -> Interval:
    """The wider of the analytic and the bootstrap interval decides."""
    if (boot_hi - boot_lo) > (analytic.hi - analytic.lo):
        return Interval(
            analytic.estimate, analytic.se, boot_lo, boot_hi, analytic.df, "bootstrap"
        )
    return analytic


def shrink(estimates: ArrayLike, standard_errors: ArrayLike) -> Shrinkage:
    """Shrink per-airport estimates toward their mean.

    ``tau2 = max(0, var(beta_h) - mean(se_h^2))``,
    ``reliability = 1 - mean(se_h^2) / var(beta_h)``,
    ``shrunk_h = mean + tau2 / (tau2 + se_h^2) * (beta_h - mean)``.
    The variance is the sample variance. With fewer than two estimates, or
    with equal estimates, reliability is NaN and every value shrinks to the
    mean.
    """
    beta = np.asarray(estimates, dtype=np.float64)
    se2 = np.asarray(standard_errors, dtype=np.float64) ** 2
    if len(beta) == 0:
        return Shrinkage(float("nan"), 0.0, float("nan"), beta.copy())
    mean = float(beta.mean())
    spread = float(beta.var(ddof=1)) if len(beta) > 1 else 0.0
    noise = float(se2.mean())
    tau2 = max(0.0, spread - noise)
    reliability = 1.0 - noise / spread if spread > 0 else float("nan")
    total = tau2 + se2
    factor = np.divide(tau2, total, out=np.zeros_like(total), where=total > 0)
    return Shrinkage(mean, tau2, reliability, mean + factor * (beta - mean))


def fisher_interval(r: float, n: int, level: float) -> tuple[float, float]:
    """Fisher z interval of a Pearson correlation over ``n`` points."""
    if n < 4 or not -1.0 < r < 1.0:
        return float("nan"), float("nan")
    z = float(np.arctanh(r))
    half = float(stats.norm.ppf(1.0 - (1.0 - level) / 2.0)) / float(np.sqrt(n - 3))
    return float(np.tanh(z - half)), float(np.tanh(z + half))
