"""Decision rules of the analysis plan as pure functions of estimates and intervals.

Every threshold is an argument. The callers pass the values of
``analysis/prereg.toml``; nothing here holds a number of its own. Bounds are
inclusive: an interval of 0.4 to 0.5 lies inside -0.5 to 0.5.
"""

from __future__ import annotations

from collections.abc import Sequence

# (estimate, lower bound, upper bound). None stands for "could not be estimated".
Estimate = tuple[float, float, float]

P_VERDICTS = ("yes", "negligible", "inconclusive")
L_VERDICTS = ("yes", "no", "inconclusive", "not_assessable", "not_read")
Q_VERDICTS = ("yes", "no", "inconclusive", "not_assessable")
P_REASONS = (
    "no_eligible_class",
    "placebo",
    "alternatives",
    "negative",
    "straddles_threshold",
)


def inside(lo: float, hi: float, bound: float) -> bool:
    """The interval lies inside ``-bound`` to ``bound``."""
    return -bound <= lo and hi <= bound


def holds(alternative: Estimate | None, interval_above: float) -> bool:
    """Same sign as the registered direction with the interval above 0.

    An alternative that could not be estimated (None) does not hold.
    """
    if alternative is None:
        return False
    estimate, lo, _ = alternative
    return estimate > interval_above and lo > interval_above


def count_holding(
    alternatives: Sequence[Estimate | None], interval_above: float
) -> int:
    """How many alternatives hold. Entries that are None count against."""
    return sum(holds(alternative, interval_above) for alternative in alternatives)


def placebo_passes(
    estimate: float,
    placebo: Estimate | None,
    *,
    bound: float,
    min_margin: float,
) -> bool:
    """Equivalence form of the placebo gate.

    Passes when the placebo interval lies inside ``-bound`` to ``bound`` and
    the estimate minus the placebo estimate is ``min_margin`` or more. A
    placebo that could not be estimated does not pass.
    """
    if placebo is None:
        return False
    placebo_estimate, lo, hi = placebo
    return inside(lo, hi, bound) and estimate - placebo_estimate >= min_margin


def verdict_p(
    n_eligible_classes: int,
    pooled: Estimate | None,
    placebo_ok: bool,
    n_holding: int,
    *,
    min_estimate: float,
    interval_above: float,
    negligible_band: float,
    alternatives_required: int,
) -> tuple[str, str | None]:
    """P: (verdict, reason). The reason is set only when P is inconclusive.

    Evaluated in the registered order: no eligible class; estimate at or above
    the minimum with the interval above 0 (then placebo, then alternatives);
    interval inside the negligible band; interval entirely below 0; anything
    else.
    """
    if n_eligible_classes == 0:
        return "inconclusive", "no_eligible_class"
    if pooled is None:
        raise ValueError("an eligible class exists, so the pooled gap must exist")
    estimate, lo, hi = pooled
    if estimate >= min_estimate and lo > interval_above:
        if not placebo_ok:
            return "inconclusive", "placebo"
        if n_holding < alternatives_required:
            return "inconclusive", "alternatives"
        return "yes", None
    if inside(lo, hi, negligible_band):
        return "negligible", None
    if hi < 0:
        return "inconclusive", "negative"
    return "inconclusive", "straddles_threshold"


def verdict_l(
    p_verdict: str,
    n_participating_classes: int,
    difference: Estimate | None,
    n_holding: int,
    *,
    min_classes: int,
    min_estimate: float,
    interval_above: float,
    no_band: float,
    alternatives_required: int,
) -> str:
    """L: read only if P is "yes", not assessable under ``min_classes`` classes."""
    if p_verdict != "yes":
        return "not_read"
    if n_participating_classes < min_classes or difference is None:
        return "not_assessable"
    estimate, lo, hi = difference
    if estimate >= min_estimate and lo > interval_above:
        return "yes" if n_holding >= alternatives_required else "inconclusive"
    if inside(lo, hi, no_band):
        return "no"
    return "inconclusive"


def verdict_q(
    n_airports: int,
    reliability: float,
    r: float,
    ci_yes: tuple[float, float],
    ci_no: tuple[float, float],
    loo_range: tuple[float, float],
    *,
    min_airports: int,
    min_reliability: float,
    loo_min_abs_r: float,
    no_band: float,
) -> str:
    """Q: the cross-airport correlation.

    Not assessable under ``min_airports`` airports or under ``min_reliability``
    (a NaN reliability counts as under). Yes: the ``ci_yes`` interval excludes
    0 and every leave-one-out r keeps the sign of r with an absolute value of
    ``loo_min_abs_r`` or more. No: the ``ci_no`` interval lies inside
    ``-no_band`` to ``no_band``. Otherwise inconclusive.
    """
    if n_airports < min_airports:
        return "not_assessable"
    if not reliability >= min_reliability:
        return "not_assessable"
    loo_lo, loo_hi = loo_range
    excludes_zero = ci_yes[0] > 0 or ci_yes[1] < 0
    same_sign = (r > 0 and loo_lo > 0) or (r < 0 and loo_hi < 0)
    strong = min(abs(loo_lo), abs(loo_hi)) >= loo_min_abs_r
    if excludes_zero and same_sign and strong:
        return "yes"
    if inside(ci_no[0], ci_no[1], no_band):
        return "no"
    return "inconclusive"
