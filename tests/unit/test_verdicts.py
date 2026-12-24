"""The verdict table: every decision rule, with the registered thresholds."""

from __future__ import annotations

import tomllib
from typing import Any

import pytest

from headwind import config
from headwind.analysis import verdicts

PREREG: dict[str, Any] = tomllib.loads(
    (config.root() / "analysis" / "prereg.toml").read_text(encoding="utf-8")
)
P_RULE = {
    "min_estimate": PREREG["p"]["min_estimate"],
    "interval_above": PREREG["p"]["interval_above"],
    "negligible_band": PREREG["p"]["negligible_band"],
    "alternatives_required": PREREG["p"]["alternatives_required"],
}
L_RULE = {
    "min_classes": PREREG["l"]["min_classes"],
    "min_estimate": PREREG["l"]["min_estimate"],
    "interval_above": PREREG["l"]["interval_above"],
    "no_band": PREREG["l"]["no_band"],
    "alternatives_required": PREREG["l"]["alternatives_required"],
}
Q_RULE = {
    "min_airports": PREREG["crossq"]["min_airports"],
    "min_reliability": PREREG["crossq"]["reliability"],
    "loo_min_abs_r": PREREG["crossq"]["loo_min_abs_r"],
    "no_band": PREREG["crossq"]["no_band"],
}
PLACEBO_RULE = {
    "bound": PREREG["placebo"]["bound"],
    "min_margin": PREREG["placebo"]["min_margin"],
}
ABOVE = PREREG["p"]["interval_above"]


def test_verdict_names_match_the_registered_lists() -> None:
    assert list(verdicts.P_VERDICTS) == PREREG["p"]["verdicts"]
    assert list(verdicts.L_VERDICTS) == PREREG["l"]["verdicts"]
    assert list(verdicts.Q_VERDICTS) == PREREG["crossq"]["verdicts"]
    assert list(verdicts.P_REASONS) == list(PREREG["inconclusive_reasons"])
    assert set(verdicts.P_REASONS) == set(PREREG["headlines"]["p_inconclusive"])


# --- placebo ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("p_estimate", "placebo", "expected"),
    [
        (3.0, (0.1, 0.0, 0.2), True),  # tight placebo near zero
        (3.0, (0.2, -0.8, 1.2), False),  # wide interval: no evidence of zero
        (0.9, (0.45, 0.4, 0.5), False),  # inside the bound, fails on the margin
        (1.0, (0.45, 0.4, 0.5), True),  # same placebo, margin of 0.55
        (3.0, (0.0, -0.5, 0.5), True),  # bounds are inclusive
        (3.0, (0.0, -0.51, 0.2), False),
        (3.0, (-0.3, -0.45, -0.15), True),  # away from zero and inside the bound
        (3.0, None, False),  # a placebo that cannot be estimated
    ],
)
def test_placebo_gate(
    p_estimate: float, placebo: verdicts.Estimate | None, expected: bool
) -> None:
    assert verdicts.placebo_passes(p_estimate, placebo, **PLACEBO_RULE) is expected


# --- alternatives ----------------------------------------------------------


def test_holds_means_positive_with_the_interval_above_zero() -> None:
    assert verdicts.holds((1.0, 0.2, 1.8), ABOVE)
    assert verdicts.holds((0.3, 0.1, 0.5), ABOVE)  # no minimum size for "holds"
    assert not verdicts.holds((1.0, -0.1, 2.1), ABOVE)
    assert not verdicts.holds((-1.0, -1.8, -0.2), ABOVE)
    assert not verdicts.holds((1.0, 0.0, 2.0), ABOVE)
    assert not verdicts.holds(None, ABOVE)


def test_an_alternative_that_cannot_be_estimated_counts_against() -> None:
    good = (2.0, 1.0, 3.0)
    assert verdicts.count_holding([good, good, good, None], ABOVE) == 3
    assert verdicts.count_holding([good, good, None, None], ABOVE) == 2
    p_three = verdicts.verdict_p(
        2,
        (3.0, 2.0, 4.0),
        True,
        verdicts.count_holding([good, good, good, None], ABOVE),
        **P_RULE,
    )
    p_two = verdicts.verdict_p(
        2,
        (3.0, 2.0, 4.0),
        True,
        verdicts.count_holding([good, good, None, None], ABOVE),
        **P_RULE,
    )
    assert p_three == ("yes", None)
    assert p_two == ("inconclusive", "alternatives")


# --- P ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n_classes", "pooled", "placebo_ok", "n_holding", "expected"),
    [
        (0, None, False, 0, ("inconclusive", "no_eligible_class")),
        (0, (3.0, 2.0, 4.0), True, 4, ("inconclusive", "no_eligible_class")),
        (2, (3.0, 2.0, 4.0), True, 4, ("yes", None)),
        (2, (3.0, 2.0, 4.0), True, 3, ("yes", None)),
        (1, (0.5, 0.1, 0.9), True, 3, ("yes", None)),  # the minimum is inclusive
        (2, (3.0, 2.0, 4.0), False, 4, ("inconclusive", "placebo")),
        (2, (3.0, 2.0, 4.0), False, 0, ("inconclusive", "placebo")),  # placebo first
        (2, (3.0, 2.0, 4.0), True, 2, ("inconclusive", "alternatives")),
        (2, (0.1, -0.2, 0.4), True, 4, ("negligible", None)),
        (2, (0.0, -0.5, 0.5), False, 0, ("negligible", None)),  # inclusive bounds
        (2, (-0.2, -0.4, -0.05), True, 4, ("negligible", None)),  # before negative
        (2, (-0.6, -1.0, -0.2), True, 4, ("inconclusive", "negative")),
        (2, (0.45, 0.30, 0.60), True, 4, ("inconclusive", "straddles_threshold")),
        (2, (0.8, -0.1, 1.7), True, 4, ("inconclusive", "straddles_threshold")),
        (2, (0.0, -0.9, 0.9), True, 4, ("inconclusive", "straddles_threshold")),
        (2, (-0.3, -0.8, 0.2), True, 4, ("inconclusive", "straddles_threshold")),
    ],
)
def test_p_table(
    n_classes: int,
    pooled: verdicts.Estimate | None,
    placebo_ok: bool,
    n_holding: int,
    expected: tuple[str, str | None],
) -> None:
    assert (
        verdicts.verdict_p(n_classes, pooled, placebo_ok, n_holding, **P_RULE)
        == expected
    )


def test_p_through_the_placebo_gate() -> None:
    """The rows of the plan, from estimates to the verdict."""
    tight = verdicts.placebo_passes(3.0, (0.1, 0.0, 0.2), **PLACEBO_RULE)
    assert verdicts.verdict_p(2, (3.0, 2.5, 3.5), tight, 4, **P_RULE) == ("yes", None)
    wide = verdicts.placebo_passes(3.0, (0.2, -0.8, 1.2), **PLACEBO_RULE)
    assert verdicts.verdict_p(2, (3.0, 2.5, 3.5), wide, 4, **P_RULE) == (
        "inconclusive",
        "placebo",
    )
    margin = verdicts.placebo_passes(0.9, (0.45, 0.4, 0.5), **PLACEBO_RULE)
    assert verdicts.verdict_p(2, (0.9, 0.6, 1.2), margin, 4, **P_RULE) == (
        "inconclusive",
        "placebo",
    )


def test_p_needs_an_estimate_when_a_class_is_eligible() -> None:
    with pytest.raises(ValueError):
        verdicts.verdict_p(1, None, True, 4, **P_RULE)


def test_every_p_outcome_has_a_headline() -> None:
    headlines = PREREG["headlines"]
    for reason in verdicts.P_REASONS:
        assert reason in headlines["p_inconclusive"]
    for verdict in verdicts.L_VERDICTS:
        if verdict != "not_read":
            assert f"l_{verdict}" in headlines["p_yes"]
    assert "p_negligible" in headlines


# --- L ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("p_verdict", "n_classes", "difference", "n_holding", "expected"),
    [
        ("negligible", 2, (2.4, 2.0, 2.8), 4, "not_read"),
        ("inconclusive", 2, (2.4, 2.0, 2.8), 4, "not_read"),
        ("yes", 1, (2.4, 2.0, 2.8), 4, "not_assessable"),  # one participating class
        ("yes", 0, None, 0, "not_assessable"),
        ("yes", 2, None, 0, "not_assessable"),
        ("yes", 2, (2.4, 2.0, 2.8), 4, "yes"),
        ("yes", 3, (0.5, 0.1, 0.9), 3, "yes"),
        ("yes", 2, (2.4, 2.0, 2.8), 2, "inconclusive"),
        ("yes", 2, (0.1, -0.3, 0.5), 0, "no"),
        ("yes", 2, (-0.1, -0.5, 0.3), 4, "no"),
        ("yes", 2, (0.4, -0.2, 1.0), 4, "inconclusive"),
        ("yes", 2, (-1.5, -2.0, -1.0), 4, "inconclusive"),
        ("yes", 2, (0.45, 0.30, 0.60), 4, "inconclusive"),
    ],
)
def test_l_table(
    p_verdict: str,
    n_classes: int,
    difference: verdicts.Estimate | None,
    n_holding: int,
    expected: str,
) -> None:
    assert (
        verdicts.verdict_l(p_verdict, n_classes, difference, n_holding, **L_RULE)
        == expected
    )


# --- Q ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n_airports", "reliability", "r", "ci95", "ci90", "loo", "expected"),
    [
        (17, 0.9, 0.8, (0.5, 0.9), (0.6, 0.9), (0.7, 0.85), "not_assessable"),
        (20, 0.4, 0.8, (0.5, 0.9), (0.6, 0.9), (0.7, 0.85), "not_assessable"),
        (20, float("nan"), 0.8, (0.5, 0.9), (0.6, 0.9), (0.7, 0.85), "not_assessable"),
        (18, 0.5, 0.8, (0.5, 0.9), (0.6, 0.9), (0.7, 0.85), "yes"),
        (20, 0.9, -0.7, (-0.9, -0.4), (-0.85, -0.45), (-0.8, -0.6), "yes"),
        # the interval excludes 0 and one leave-one-out r falls under 0.3
        (20, 0.9, 0.5, (0.07, 0.77), (0.15, 0.74), (0.25, 0.6), "inconclusive"),
        # a leave-one-out r changes sign
        (20, 0.9, 0.45, (0.01, 0.74), (0.08, 0.71), (-0.05, 0.6), "inconclusive"),
        (20, 0.9, 0.3, (-0.16, 0.66), (-0.09, 0.61), (0.2, 0.4), "inconclusive"),
        (20, 0.9, 0.0, (-0.44, 0.44), (-0.38, 0.38), (-0.1, 0.1), "inconclusive"),
        (85, 0.9, 0.02, (-0.19, 0.23), (-0.16, 0.2), (0.0, 0.04), "no"),
        (43, 0.9, 0.0, (-0.3, 0.3), (-0.25, 0.25), (-0.05, 0.05), "no"),
    ],
)
def test_q_table(
    n_airports: int,
    reliability: float,
    r: float,
    ci95: tuple[float, float],
    ci90: tuple[float, float],
    loo: tuple[float, float],
    expected: str,
) -> None:
    assert (
        verdicts.verdict_q(n_airports, reliability, r, ci95, ci90, loo, **Q_RULE)
        == expected
    )
