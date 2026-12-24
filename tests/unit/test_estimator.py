"""The within-cell estimator: formula, SQL identity, weights, edge cases."""

from __future__ import annotations

import numpy as np
import pytest

from headwind import config
from headwind.analysis import estimator


def _panel(seed: int = 3, n: int = 4000) -> dict[str, np.ndarray]:
    """A toy panel: 60 cells over 30 weeks, effect 2.5, cell and week shocks.

    Treatment is more likely in cells with a high level, so a comparison that
    ignores cells is biased. Some cells end with one side only.
    """
    rng = np.random.default_rng(seed)
    cell = rng.integers(0, 60, size=n)
    week = 202001 + rng.integers(0, 30, size=n)
    level = rng.normal(100.0, 30.0, size=60)
    p_treated = np.clip(0.05 + (level - 70.0) / 300.0, 0.0, 0.6)
    treated = rng.random(n) < p_treated[cell]
    week_shock = rng.normal(0.0, 1.0, size=30)
    y = (
        level[cell]
        + 2.5 * treated
        + week_shock[week - 202001] * treated
        + rng.normal(0.0, 3.0, size=n)
    )
    return {"y": y, "treated": treated, "cell": cell, "week": week}


def _by_rows(
    y: np.ndarray, treated: np.ndarray, cell: np.ndarray, week: np.ndarray
) -> tuple[float, dict[int, float], int]:
    """The plan's formulas, row by row with plain loops."""
    t = treated.astype(float)
    keep = np.zeros(len(y), dtype=bool)
    for c in np.unique(cell):
        rows = cell == c
        if 0 < t[rows].sum() < rows.sum():
            keep |= rows
    x = np.zeros(len(y))
    y_tilde = np.zeros(len(y))
    for c in np.unique(cell[keep]):
        rows = cell == c
        x[rows] = t[rows] - t[rows].mean()
        y_tilde[rows] = y[rows] - y[rows].mean()
    sum_x2 = float((x[keep] ** 2).sum())
    beta = float((x[keep] * y_tilde[keep]).sum()) / sum_x2
    scores = {
        int(g): float(
            (x[keep & (week == g)] * (y_tilde - beta * x)[keep & (week == g)]).sum()
        )
        / sum_x2
        for g in np.unique(week[keep])
    }
    return beta, scores, int(len(np.unique(week[keep & treated])))


def test_matches_the_row_level_formulas() -> None:
    panel = _panel()
    result = estimator.within_cell(**panel)
    assert result is not None
    beta, scores, treated_weeks = _by_rows(**panel)
    assert result.beta == pytest.approx(beta, abs=1e-10)
    assert [int(week) for week in result.weeks] == sorted(scores)
    assert result.scores == pytest.approx(
        [scores[int(week)] for week in result.weeks], abs=1e-12
    )
    assert result.treated_weeks == treated_weeks
    assert abs(float(result.scores.sum())) < 1e-12
    assert 2.0 < result.beta < 3.0


def test_sql_identity() -> None:
    """beta equals sum_c(w_c * d_c) / sum_c(w_c), computed by DuckDB."""
    panel = _panel(seed=11)
    connection = config.connect(None)
    try:
        connection.execute(
            "create table flights (y double, treated boolean, cell bigint, week bigint)"
        )
        connection.executemany(
            "insert into flights values (?, ?, ?, ?)",
            [
                (float(y), bool(t), int(c), int(w))
                for y, t, c, w in zip(
                    panel["y"],
                    panel["treated"],
                    panel["cell"],
                    panel["week"],
                    strict=True,
                )
            ],
        )
        row = connection.execute(
            """
            with cells as (
                select
                    cell,
                    count(*) filter (where treated) as n1,
                    count(*) filter (where not treated) as n0,
                    avg(y) filter (where treated) as mean1,
                    avg(y) filter (where not treated) as mean0
                from flights
                group by cell
                having count(*) filter (where treated) > 0
                   and count(*) filter (where not treated) > 0
            )
            select
                sum(n1 * n0 / (n1 + n0) * (mean1 - mean0)) / sum(n1 * n0 / (n1 + n0)),
                sum(n1), sum(n0), count(*)
            from cells
            """
        ).fetchall()[0]
        arrays = connection.execute(
            "select y, treated, cell, week from flights"
        ).fetchnumpy()
    finally:
        connection.close()
    result = estimator.within_cell(
        arrays["y"], arrays["treated"], arrays["cell"], arrays["week"]
    )
    assert result is not None
    assert result.beta == pytest.approx(row[0], abs=1e-6)
    assert result.n_treated == row[1]
    assert result.n_control == row[2]
    assert result.n_cells == row[3]


def test_sum_of_x2_is_the_sum_of_cell_weights() -> None:
    panel = _panel(seed=5)
    result = estimator.within_cell(**panel)
    assert result is not None
    weights = 0.0
    for c in np.unique(panel["cell"]):
        rows = panel["cell"] == c
        n1 = float(panel["treated"][rows].sum())
        n0 = float(rows.sum()) - n1
        if n1 and n0:
            weights += n1 * n0 / (n1 + n0)
    assert result.sum_x2 == pytest.approx(weights, rel=1e-12)


def test_weights_equal_repeated_rows() -> None:
    rng = np.random.default_rng(2)
    panel = _panel(seed=8, n=600)
    times = rng.integers(1, 4, size=600)
    repeated = {name: np.repeat(values, times) for name, values in panel.items()}
    weighted = estimator.within_cell(**panel, weight=times)
    direct = estimator.within_cell(**repeated)
    assert weighted is not None and direct is not None
    assert weighted.beta == pytest.approx(direct.beta, abs=1e-10)
    assert weighted.scores == pytest.approx(direct.scores, abs=1e-12)
    assert weighted.n_treated == direct.n_treated
    assert weighted.treated_weeks == direct.treated_weeks


def test_group_means_with_weights_equal_the_rows() -> None:
    """Rows collapsed to (cell, week, side) means with counts give the same fit.

    This is how a daily value shared by every arrival of an airport-day enters:
    one row per day, weight = arrivals.
    """
    panel = _panel(seed=9, n=1500)
    keys = np.stack([panel["cell"], panel["week"], panel["treated"].astype(int)])
    groups, inverse = np.unique(keys, axis=1, return_inverse=True)
    inverse = inverse.reshape(-1)
    counts = np.bincount(inverse)
    means = np.bincount(inverse, weights=panel["y"]) / counts
    collapsed = estimator.within_cell(
        means, groups[2].astype(bool), groups[0], groups[1], weight=counts
    )
    rows = estimator.within_cell(**panel)
    assert collapsed is not None and rows is not None
    assert collapsed.beta == pytest.approx(rows.beta, abs=1e-10)
    assert collapsed.scores == pytest.approx(rows.scores, abs=1e-12)


def test_composition_is_removed_by_the_cells() -> None:
    """Long flights banked in foggy hours, no true effect: the estimate is 0."""
    rng = np.random.default_rng(4)
    n = 6000
    long_haul = rng.random(n) < 0.3
    cell = np.where(long_haul, 1, 0)
    treated = rng.random(n) < np.where(long_haul, 0.6, 0.05)
    y = np.where(long_haul, 580.0, 90.0) + rng.normal(0.0, 2.0, size=n)
    week = 202001 + rng.integers(0, 40, size=n)
    result = estimator.within_cell(y, treated, cell, week)
    assert result is not None
    naive = float(y[treated].mean() - y[~treated].mean())
    assert naive > 8.0
    assert abs(result.beta) < 0.3


def test_cells_with_one_side_do_not_contribute() -> None:
    y = np.array([10.0, 12.0, 50.0, 51.0, 70.0, 99.0])
    treated = np.array([False, True, False, False, True, True])
    cell = np.array(["a", "a", "b", "b", "c", "c"])
    week = np.array([202001, 202002, 202003, 202003, 202004, 202005])
    result = estimator.within_cell(y, treated, cell, week)
    assert result is not None
    assert result.beta == pytest.approx(2.0)
    assert result.n_cells == 1
    assert (result.n_treated, result.n_control) == (1.0, 1.0)
    assert list(result.weeks) == [202001, 202002]
    assert result.treated_weeks == 1


def test_no_contributing_cell_gives_none() -> None:
    y = np.array([1.0, 2.0, 3.0])
    treated = np.array([True, True, False])
    cell = np.array([1, 1, 2])
    week = np.array([202001, 202001, 202002])
    assert estimator.within_cell(y, treated, cell, week) is None
    empty = np.array([], dtype=float)
    assert estimator.within_cell(empty, empty.astype(bool), empty, empty) is None


def test_rejects_misaligned_or_unknown_input() -> None:
    with pytest.raises(ValueError):
        estimator.within_cell([1.0, 2.0], [True], [1, 1], [1, 1])
    with pytest.raises(ValueError):
        estimator.within_cell([1.0, np.nan], [True, False], [1, 1], [1, 1])


def test_week_counts_of_one_reproduce_beta_and_two_repeat_the_week() -> None:
    panel = _panel(seed=6, n=1200)
    table = estimator.cell_weeks(**panel)
    result = estimator.fit(table)
    assert result is not None
    ones = np.ones(len(result.weeks))
    assert estimator.beta_with_week_counts(table, result.weeks, ones) == pytest.approx(
        result.beta, abs=1e-10
    )

    twice = ones.copy()
    twice[3] = 2
    again = panel["week"] == result.weeks[3]
    doubled = {
        name: np.concatenate([values, values[again]]) for name, values in panel.items()
    }
    direct = estimator.within_cell(**doubled)
    assert direct is not None
    assert estimator.beta_with_week_counts(table, result.weeks, twice) == pytest.approx(
        direct.beta, abs=1e-10
    )


def test_row_order_does_not_change_the_estimate() -> None:
    panel = _panel(seed=12, n=900)
    order = np.random.default_rng(0).permutation(900)
    shuffled = {name: values[order] for name, values in panel.items()}
    first = estimator.within_cell(**panel)
    second = estimator.within_cell(**shuffled)
    assert first is not None and second is not None
    assert first.beta == pytest.approx(second.beta, abs=1e-10)
    assert first.scores == pytest.approx(second.scores, abs=1e-12)
