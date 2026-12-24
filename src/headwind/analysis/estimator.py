"""The within-cell estimator and its per-week influence scores.

Pure functions on numpy arrays. One row is one unit (a flight, or a group of
identical units carried by ``weight``); ``cell`` is the fixed effect (directed
route x year-month x 6-hour block for flights) and ``week`` the ISO week, the
independent unit of the variance.

Only cells with at least one treated and one control unit contribute. With
``x = T - mean_c(T)`` and ``y~ = y - mean_c(y)`` inside each cell:

    beta  = sum(x * y~) / sum(x^2)
          = sum_c(w_c * d_c) / sum_c(w_c),   w_c = n1 n0 / (n1 + n0)
    psi_g = sum_{i in week g}(x_i * (y~_i - beta * x_i)) / sum(x^2)

where ``d_c`` is the treated mean minus the control mean of cell ``c``. Inside
a cell ``x`` takes two values, so every sum above is a function of four numbers
per (cell, week): treated and control counts and treated and control sums of
``y``. ``cell_weeks`` reduces the rows to that table once, ``fit`` computes
``beta`` and the scores from it, and the week bootstrap reweights the same
table. Sums run over the sorted (cell, week) pairs, so a caller that passes
rows in a fixed order gets the same bits on every run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]


@dataclass(frozen=True)
class CellWeeks:
    """Counts and sums per (cell, week), contributing cells only.

    Rows are sorted by cell, then week. ``cell`` is a dense code from 0 to
    ``n_cells - 1``; ``week`` keeps the labels passed in (integers such as
    ``iso_year * 100 + iso_week``).
    """

    cell: IntArray
    week: IntArray
    n1: FloatArray  # treated units
    n0: FloatArray  # control units
    s1: FloatArray  # sum of y over treated units
    s0: FloatArray  # sum of y over control units
    n_cells: int


@dataclass(frozen=True)
class Fit:
    """One estimate with what its variance and its counts need."""

    beta: float
    sum_x2: float  # sum(x^2), equal to the sum of the cell weights w_c
    weeks: IntArray  # sorted labels of the weeks with a unit in a contributing cell
    scores: FloatArray  # psi_g, one per entry of ``weeks``
    treated_weeks: int  # weeks with a treated unit in a contributing cell
    n_treated: float
    n_control: float
    n_cells: int


def _sum_by(code: NDArray[Any], values: FloatArray, size: int) -> FloatArray:
    """Sum of ``values`` per integer code, in row order."""
    return np.bincount(code, weights=values, minlength=size).astype(np.float64)


def cell_weeks(
    y: ArrayLike,
    treated: ArrayLike,
    cell: ArrayLike,
    week: ArrayLike,
    weight: ArrayLike | None = None,
) -> CellWeeks:
    """Reduce rows to counts and sums per (cell, week) of contributing cells.

    ``treated`` is boolean (True = treated, False = control); rows outside
    both sides must be dropped by the caller. ``weight`` is the number of
    units a row stands for (default 1), with ``y`` the mean of those units.
    """
    outcome = np.asarray(y, dtype=np.float64)
    is_treated = np.asarray(treated, dtype=bool)
    cells: NDArray[Any] = np.asarray(cell)
    weeks = np.asarray(week, dtype=np.int64)
    units = (
        np.ones(outcome.shape, dtype=np.float64)
        if weight is None
        else np.asarray(weight, dtype=np.float64)
    )
    if not (
        outcome.shape == is_treated.shape == cells.shape == weeks.shape == units.shape
        and outcome.ndim == 1
    ):
        raise ValueError("y, treated, cell, week and weight must be 1-d and aligned")
    if np.isnan(outcome).any() or np.isnan(units).any() or (units < 0).any():
        raise ValueError("y and weight must be known, weight must be 0 or more")

    cell_code = np.unique(cells, return_inverse=True)[1].reshape(-1)
    n_all = int(cell_code.max()) + 1 if cell_code.size else 0
    n1_cell = _sum_by(cell_code, units * is_treated, n_all)
    n0_cell = _sum_by(cell_code, units * ~is_treated, n_all)
    contributing = (n1_cell > 0) & (n0_cell > 0)
    keep = contributing[cell_code] & (units > 0)

    dense = np.cumsum(contributing) - 1  # code among contributing cells
    kept_cell = dense[cell_code[keep]].astype(np.int64)
    week_labels, week_code = np.unique(weeks[keep], return_inverse=True)
    n_weeks = max(len(week_labels), 1)
    pair, group = np.unique(
        kept_cell * n_weeks + week_code.reshape(-1), return_inverse=True
    )
    group = group.reshape(-1)
    n_groups = len(pair)
    w1 = units[keep] * is_treated[keep]
    w0 = units[keep] * ~is_treated[keep]
    return CellWeeks(
        cell=(pair // n_weeks).astype(np.int64),
        week=week_labels[pair % n_weeks].astype(np.int64),
        n1=_sum_by(group, w1, n_groups),
        n0=_sum_by(group, w0, n_groups),
        s1=_sum_by(group, w1 * outcome[keep], n_groups),
        s0=_sum_by(group, w0 * outcome[keep], n_groups),
        n_cells=int(contributing.sum()),
    )


def fit(table: CellWeeks) -> Fit | None:
    """``beta`` and the per-week influence scores from a (cell, week) table.

    Returns None when no cell holds both a treated and a control unit.
    """
    if table.n_cells == 0:
        return None
    n1 = _sum_by(table.cell, table.n1, table.n_cells)
    n0 = _sum_by(table.cell, table.n0, table.n_cells)
    total = _sum_by(table.cell, table.s1 + table.s0, table.n_cells)
    share = (n1 / (n1 + n0))[table.cell]  # mean_c(T)
    mean_y = (total / (n1 + n0))[table.cell]  # mean_c(y)

    # Per (cell, week): sum(x * y~) and sum(x^2), with x = 1 - share on treated
    # rows and -share on control rows.
    xy = (1.0 - share) * (table.s1 - table.n1 * mean_y) - share * (
        table.s0 - table.n0 * mean_y
    )
    x2 = table.n1 * (1.0 - share) ** 2 + table.n0 * share**2
    sum_x2 = float(x2.sum())
    beta = float(xy.sum()) / sum_x2

    weeks, week_code = np.unique(table.week, return_inverse=True)
    scores = _sum_by(week_code.reshape(-1), xy - beta * x2, len(weeks)) / sum_x2
    return Fit(
        beta=beta,
        sum_x2=sum_x2,
        weeks=weeks.astype(np.int64),
        scores=scores,
        treated_weeks=int(len(np.unique(table.week[table.n1 > 0]))),
        n_treated=float(table.n1.sum()),
        n_control=float(table.n0.sum()),
        n_cells=table.n_cells,
    )


def within_cell(
    y: ArrayLike,
    treated: ArrayLike,
    cell: ArrayLike,
    week: ArrayLike,
    weight: ArrayLike | None = None,
) -> Fit | None:
    """The within-cell estimate of treated against control rows.

    ``y`` outcome, ``treated`` boolean, ``cell`` any sortable label, ``week``
    an integer label, ``weight`` optional units per row. Returns None when no
    cell holds both sides.
    """
    return fit(cell_weeks(y, treated, cell, week, weight))


def beta_with_week_counts(
    table: CellWeeks,
    weeks: IntArray,
    counts: ArrayLike,
    positions: IntArray | None = None,
) -> float:
    """``beta`` when week ``weeks[j]`` is taken ``counts[j]`` times.

    The recomputation at cell level that the week bootstrap needs: cell counts
    and sums are rebuilt from the reweighted (cell, week) rows, so a cell that
    loses one of its sides in a draw drops out by itself. ``weeks`` must be
    sorted and hold every week of the table. ``positions`` is the place of each
    row's week in ``weeks`` (``np.searchsorted(weeks, table.week)``): a caller
    that takes many draws on one table computes it once. NaN when nothing
    contributes.
    """
    where = np.searchsorted(weeks, table.week) if positions is None else positions
    times = np.asarray(counts, dtype=np.float64)[where]
    n1 = _sum_by(table.cell, times * table.n1, table.n_cells)
    n0 = _sum_by(table.cell, times * table.n0, table.n_cells)
    s1 = _sum_by(table.cell, times * table.s1, table.n_cells)
    s0 = _sum_by(table.cell, times * table.s0, table.n_cells)
    both = (n1 > 0) & (n0 > 0)
    if not both.any():
        return float("nan")
    size = n1[both] + n0[both]
    # w_c * d_c = (n0 * s1 - n1 * s0) / (n1 + n0) and w_c = n1 * n0 / (n1 + n0).
    numerator = float(((n0[both] * s1[both] - n1[both] * s0[both]) / size).sum())
    return numerator / float((n1[both] * n0[both] / size).sum())
