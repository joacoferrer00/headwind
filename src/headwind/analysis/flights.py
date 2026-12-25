"""Flight analyses on the built marts: eligibility, P, L, placebo, checks, variants, C.

Every threshold comes from ``analysis/prereg.toml``. The order of work follows
the registered plan:

1. Eligibility of each weather class, computed once on the primary thresholds
   and the study airports. Rule 1 reads the event validation of ``official.py``.
   The resulting class set is frozen (a tuple) and passed to every band and
   every variant.
2. P: the pooled gap of the eligible classes in high-load months.
3. The placebo and the departure check.
4. L: the class-standardised difference between high and low load, with every
   class difference behind it.
5. Every registered variant, as one parameter set of the same functions.
6. Per-airport gaps (H), the input of the cross-airport question (Q, in
   ``crossq.py``) and the capture summary (C).

Readings added after the first full run are listed in ``docs/deviations.md``
and computed by the same functions: the placebo in the other load bands,
wider clusters and more bootstrap draws for P and L, the period split of the
high band and each period against the low band, L net of its placebo, the other
readings of the sample rules, and the per-airport gap standardised by weather
class. Their rows carry
``registered: false`` and no decision rule reads them.

No flight row reaches Python. One read of ``main.mart_flights_at_hub`` returns
a panel: one row per cell (directed route x year-month x 6-hour block), ISO
week and side, with the number of flights and the sum of their minutes, for
the cells that hold at least one flight exposed to an adverse class. Every
estimate is then a selection of panel rows handed to ``estimator.cell_weeks``,
and the bootstrap reweights the resulting (cell, week) tables.

``analyse()`` is a pure function of the marts and the pre-registration.
``run()`` is the CLI entry: it writes ``<analysis>/flights.json`` with
unrounded numbers, sorted keys and no clock.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

import duckdb
import numpy as np
from numpy.typing import NDArray
from scipy import stats

from headwind import config
from headwind.analysis import crossq, estimator, inference, official, verdicts

BoolArray = NDArray[np.bool_]
FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]

BANDS: Final = ("high", "mid", "low")
CONTROL: Final = 0  # side code of a control row; adverse class i has code i + 1
RESULT_FILE: Final = "flights.json"

# === mart reads: begin ======================================================
# Every statement of this module that reads a mart (rule 1 of the eligibility
# reads the airport-day table through official.py). Columns follow the column
# contract of the marts. The values in braces are built by _panel_sql() and
# its neighbours from analysis/prereg.toml, never from outside input.

HUBS_SQL: Final = """
select icao, role
from main.dim_airport
order by icao
"""

# One row per (cell, ISO week, side). side: 0 control, k adverse class k, in
# the order of weather.adverse_classes. Only cells with a flight on an adverse
# side are returned: no other cell can contribute to any contrast. The hub
# code is the position of the airport in HUBS_SQL.
PANEL_SQL: Final = """
with hubs as (
    select
        icao,
        role = 'study' as is_study,
        row_number() over (order by icao) - 1 as hub
    from main.dim_airport
),

flights as (
    select
        h.hub,
        h.is_study,
        f.route_key,
        f.year_month,
        f.block_6h,
        f.iso_year_week,
        f.load_band,
        f.tracked_minutes_wins as minutes,
        {side} as side
    from main.mart_flights_at_hub as f
    inner join hubs as h on f.hub_icao = h.icao
    inner join main.mart_weather_coverage as c
        on f.hub_icao = c.icao and year(f.event_date) = c.year
    where f.hub_role = '{hub_role}' and c.in_weather_analysis and {sample}
),

kept as (
    select * from flights where side is not null
),

cells as (
    select
        route_key,
        year_month,
        block_6h
    from kept
    group by route_key, year_month, block_6h
    having count(*) filter (where side > 0) > 0
)

select
    dense_rank() over (order by k.route_key, k.year_month, k.block_6h) - 1 as cell,
    dense_rank() over (order by k.route_key) - 1 as route,
    k.hub,
    k.is_study,
    cast(replace(k.year_month, '-', '') as integer) as month,
    case k.load_band when 'high' then 0 when 'mid' then 1 when 'low' then 2 else -1 end
        as band,
    k.iso_year_week as week,
    k.side,
    count(*) as flights,
    fsum(k.minutes) as minutes
from kept as k
inner join cells as s
    on k.route_key = s.route_key and k.year_month = s.year_month and k.block_6h = s.block_6h
group by
    k.route_key, k.year_month, k.block_6h, k.hub, k.is_study, k.load_band,
    k.iso_year_week, k.side
order by cell, week, k.side
"""

# Arrivals by airport, load band and what the primary design does with them.
COUNTS_SQL: Final = """
select
    f.hub_icao as icao,
    f.load_band,
    case
        when not c.in_weather_analysis then 'outside_weather_analysis'
        when f.exposure_primary in ({adverse}) then f.exposure_primary
        when {control} then 'control'
        when f.exposure_primary = 'benign' then 'benign_on_adverse_day'
        else f.exposure_primary
    end as category,
    count(*) as flights
from main.mart_flights_at_hub as f
inner join main.mart_weather_coverage as c
    on f.hub_icao = c.icao and year(f.event_date) = c.year
where f.hub_role = 'arrival'
group by 1, 2, 3
order by 1, 2, 3
"""

# Dates ordered by the number of arrivals exposed to an adverse class at the
# study airports (variant drop_top1pct_dates).
ADVERSE_DATES_SQL: Final = """
select
    cast(f.event_date as varchar) as event_date,
    count(*) filter (where f.exposure_primary in ({adverse})) as adverse_arrivals
from main.mart_flights_at_hub as f
inner join main.dim_airport as a on f.hub_icao = a.icao
where f.hub_role = 'arrival' and a.role = 'study'
group by f.event_date
order by adverse_arrivals desc, f.event_date
"""

# C: movements seen by the receivers over official movements, per year.
CAPTURE_SQL: Final = """
select
    icao,
    year,
    sum(opensky_movements) as opensky_movements,
    sum(official_movements_covered) as official_movements_covered
from main.mart_capture_month
group by icao, year
order by icao, year
"""

# === mart reads: end ========================================================

_NAME: Final = re.compile(r"^[a-z0-9_]+$")
_SPEC_LABELS: Final = frozenset(
    {"name", "id", "p_id", "l_id", "label", "needs", "role"}
)
_SPEC_SETTINGS: Final = frozenset(
    {
        "scheme",
        "exposure",
        "bands",
        "high_window",
        "low_window",
        "control",
        "drop_top_date_share",
        "airports",
        "leave_one_out",
    }
)


@dataclass(frozen=True)
class Sample:
    """One read of the flight mart: which flights, and what puts them on a side.

    ``exposure`` is the column whose class puts a flight on the treated side.
    ``control`` names the control rule: ``benign_clear_day`` (benign exposure
    on a day with no adverse hour, primary scheme, the registered control),
    ``any_benign`` or ``benign_day`` (day class benign). With ``placebo`` the
    sample is the registered control flights and every flight that is not
    treated by ``exposure`` stays on the control side; ``placebo_benign_only``
    reads as control only those whose ``exposure`` is benign, and its contrast
    is taken without ``rest_is_control``.
    """

    hub_role: str = "arrival"
    exposure: str = "exposure_primary"
    control: str = "benign_clear_day"
    placebo: bool = False
    placebo_benign_only: bool = False
    dropped_dates: tuple[str, ...] = ()


@dataclass(frozen=True)
class Panel:
    """Flights of one sample, counted per (cell, week, side). Rows are sorted."""

    cell: IntArray
    route: IntArray
    hub: IntArray
    study: BoolArray
    month: IntArray  # year * 100 + month
    band: IntArray  # position in BANDS, from the official ratio
    week: IntArray  # ISO year * 100 + ISO week
    side: IntArray
    flights: FloatArray
    minutes: FloatArray  # sum of the winsorised minutes of the row's flights

    @property
    def n_cells(self) -> int:
        return int(self.cell.max()) + 1 if len(self.cell) else 0


@dataclass(frozen=True)
class Bands:
    """How a cell gets its load band: the official ratio, or calendar windows.

    ``windows`` maps a band to its first and last month (``year * 100 +
    month``, inclusive). A band without a window holds no cell.
    """

    windows: dict[str, tuple[int, int]] | None = None

    def rows(self, panel: Panel, band: str) -> BoolArray:
        if self.windows is None:
            return np.asarray(panel.band == BANDS.index(band), dtype=np.bool_)
        if band not in self.windows:
            return np.zeros(len(panel.cell), dtype=np.bool_)
        first, last = self.windows[band]
        return np.asarray(
            (panel.month >= first) & (panel.month <= last), dtype=np.bool_
        )


@dataclass(frozen=True)
class Term:
    """One contrast: its (cell, week) table for the bootstrap, and its fit."""

    table: estimator.CellWeeks
    fit: estimator.Fit


@dataclass(frozen=True)
class Rules:
    level: float
    min_flights: int
    draws: int
    seed: int


load_prereg = official.load_prereg


def month_number(month: str) -> int:
    """``'2019-01'`` as 201901."""
    year, number = month.split("-")
    return int(year) * 100 + int(number)


def next_month(month: int) -> int:
    """The month after ``year * 100 + month``."""
    return month + 89 if month % 100 == 12 else month + 1


def week_number(week: IntArray) -> IntArray:
    """ISO week labels (``iso_year * 100 + iso_week``) as consecutive integers.

    Two labels that follow each other in the calendar differ by one, across a
    year end too.
    """

    def ordinal(label: int) -> int:
        monday = dt.date.fromisocalendar(label // 100, label % 100, 1)
        return (monday.toordinal() - 1) // 7

    labels, inverse = np.unique(week, return_inverse=True)
    numbers = np.asarray([ordinal(int(label)) for label in labels], dtype=np.int64)
    found: IntArray = numbers[inverse.reshape(-1)]
    return found


def enough_flights(n_treated: float, n_control: float, minimum: int) -> bool:
    """The publication rule: both sides hold at least ``minimum`` flights.

    One definition for the analysis (``publishable``, which also picks the
    airports of H) and for the export (which empties the estimate).
    """
    return min(n_treated, n_control) >= minimum


def _adverse_classes(prereg: dict[str, Any]) -> tuple[str, ...]:
    classes = tuple(str(name) for name in prereg["weather"]["adverse_classes"])
    for name in classes:
        if not _NAME.match(name):
            raise ValueError(f"unexpected class name {name!r}")
    return classes


def _quoted(names: Sequence[str]) -> str:
    return ", ".join(f"'{name}'" for name in names)


def _clear_day(prereg: dict[str, Any]) -> str:
    """The registered control: benign exposure on a day with no adverse hour."""
    hours = int(prereg["design"]["control_max_adverse_hours"])
    return f"f.exposure_primary = 'benign' and f.hub_day_adverse_hours <= {hours}"


def _panel_sql(prereg: dict[str, Any], sample: Sample) -> str:
    if sample.hub_role not in ("arrival", "departure"):
        raise ValueError(f"unknown hub role {sample.hub_role!r}")
    if not _NAME.match(sample.exposure):
        raise ValueError(f"unexpected exposure column {sample.exposure!r}")
    clear = _clear_day(prereg)
    control = {
        "benign_clear_day": clear,
        "any_benign": "f.exposure_primary = 'benign'",
        "benign_day": "f.day_class = 'benign'",
    }[sample.control]
    prefix = "adverse_" if sample.exposure == "day_class" else ""
    whens = " ".join(
        f"when '{prefix}{name}' then {code}"
        for code, name in enumerate(_adverse_classes(prereg), start=1)
    )
    if sample.placebo:
        rest = (
            f"when 'benign' then {CONTROL}"
            if sample.placebo_benign_only
            else f"else {CONTROL}"
        )
        side = f"case f.{sample.exposure} {whens} {rest} end"
        where = f"{clear} and f.{sample.exposure} <> 'unknown'"
    else:
        side = (
            f"case f.{sample.exposure} {whens} "
            f"else case when {control} then {CONTROL} end end"
        )
        where = "true"
    if sample.dropped_dates:
        dates = ", ".join(
            f"date '{dt.date.fromisoformat(day).isoformat()}'"
            for day in sample.dropped_dates
        )
        where += f" and f.event_date not in ({dates})"
    return PANEL_SQL.format(side=side, hub_role=sample.hub_role, sample=where)


def load_panel(
    connection: duckdb.DuckDBPyConnection, prereg: dict[str, Any], sample: Sample
) -> Panel:
    """Read one sample of the flight mart as a panel."""
    result = connection.execute(_panel_sql(prereg, sample)).fetchnumpy()

    def integers(name: str) -> IntArray:
        return np.asarray(result[name], dtype=np.int64)

    return Panel(
        cell=integers("cell"),
        route=integers("route"),
        hub=integers("hub"),
        study=np.asarray(result["is_study"], dtype=np.bool_),
        month=integers("month"),
        band=integers("band"),
        week=integers("week"),
        side=integers("side"),
        flights=np.asarray(result["flights"], dtype=np.float64),
        minutes=np.asarray(result["minutes"], dtype=np.float64),
    )


def term(
    panel: Panel,
    codes: Sequence[int],
    rows: BoolArray,
    rest_is_control: bool = False,
) -> Term | None:
    """The within-cell contrast of the sides in ``codes`` against control.

    ``rows`` selects panel rows (airports, bands, routes). Rows of another
    adverse class are left out, unless ``rest_is_control`` puts them on the
    control side (the placebo). None when no cell holds both sides.
    """
    if not codes:
        return None
    treated = np.isin(panel.side, list(codes))
    keep = rows & (treated | (panel.side == CONTROL) | rest_is_control)
    if not keep.any():
        return None
    table = estimator.cell_weeks(
        panel.minutes[keep] / panel.flights[keep],
        treated[keep],
        panel.cell[keep],
        panel.week[keep],
        panel.flights[keep],
    )
    fit = estimator.fit(table)
    return None if fit is None else Term(table, fit)


def block(
    terms: Sequence[Term | None],
    coefficients: Sequence[float],
    rules: Rules,
    bootstrap: bool = False,
) -> dict[str, Any]:
    """``sum_j(a_j * beta_j)`` with its interval and counts, as a result row.

    ``estimable`` is false when a term has no contributing cell or the
    combination has fewer than two treated weeks; the reason is recorded.
    ``publishable`` is false when either side holds fewer than
    ``min_flights_published`` flights (``enough_flights``).
    Counts are summed over the terms, ``treated_weeks`` is the smallest among
    them (the one behind the degrees of freedom). With ``bootstrap`` the
    week-block percentile interval is added and the wider interval decides.
    """
    row: dict[str, Any] = {
        "estimate": None,
        "se": None,
        "ci_lo": None,
        "ci_hi": None,
        "ci_method": None,
        "df": None,
        "n_treated": 0.0,
        "n_control": 0.0,
        "n_cells": 0,
        "treated_weeks": 0,
        "weeks": 0,
        "estimable": False,
        "publishable": False,
        "reason": "no_contributing_cell",
    }
    present = [item for item in terms if item is not None]
    if not present or len(present) != len(terms):
        return row
    fits = [item.fit for item in present]
    combination = inference.combine(fits, coefficients)
    row.update(
        n_treated=sum(fit.n_treated for fit in fits),
        n_control=sum(fit.n_control for fit in fits),
        n_cells=sum(fit.n_cells for fit in fits),
        treated_weeks=combination.treated_weeks,
        weeks=len(combination.weeks),
    )
    interval = inference.analytic_interval(
        combination.estimate, combination.scores, combination.treated_weeks, rules.level
    )
    if interval is None:
        row["reason"] = "under_two_treated_weeks"
        return row
    if bootstrap:
        draws = inference.week_bootstrap(
            [item.table for item in present], coefficients, rules.draws, rules.seed
        )
        boot_lo, boot_hi = inference.percentile_interval(draws, rules.level)
        row.update(
            analytic_lo=interval.lo,
            analytic_hi=interval.hi,
            bootstrap_lo=boot_lo,
            bootstrap_hi=boot_hi,
            bootstrap_draws=rules.draws,
        )
        interval = inference.wider_interval(interval, boot_lo, boot_hi)
    row.update(
        estimate=interval.estimate,
        se=interval.se,
        ci_lo=interval.lo,
        ci_hi=interval.hi,
        ci_method=interval.method,
        df=interval.df,
        estimable=True,
        publishable=enough_flights(
            row["n_treated"], row["n_control"], rules.min_flights
        ),
        reason=None,
    )
    return row


def week_lag1(
    terms: Sequence[Term | None], coefficients: Sequence[float]
) -> tuple[float, int]:
    """Lag-1 correlation of the combined week scores of ``sum_j(a_j * beta_j)``."""
    fits = [_require(item).fit for item in terms]
    combined = inference.combine(fits, coefficients)
    return inference.lag1_correlation(week_number(combined.weeks), combined.scores)


def as_estimate(row: dict[str, Any]) -> verdicts.Estimate | None:
    """A result row as the (estimate, lo, hi) the decision rules read."""
    if not row["estimable"]:
        return None
    return float(row["estimate"]), float(row["ci_lo"]), float(row["ci_hi"])


def standardised(
    terms: Sequence[Term | None], weights: Sequence[float], rules: Rules
) -> dict[str, Any]:
    """``sum_k(w_k * beta_k)``: one contrast per weather class, fixed weights.

    A weighted sum is only as good as its thinnest class, so it is publishable
    when every class holds enough flights on both sides.
    ``min_class_treated`` is the smallest treated count among the classes, 0
    when a class has no contrast.
    """
    row = block(terms, weights, rules)
    present = [item.fit for item in terms if item is not None]
    complete = bool(terms) and len(present) == len(terms)
    row["publishable"] = bool(row["estimable"]) and all(
        enough_flights(fit.n_treated, fit.n_control, rules.min_flights)
        for fit in present
    )
    row["min_class_treated"] = (
        min(fit.n_treated for fit in present) if complete else 0.0
    )
    return row


# --- eligibility ------------------------------------------------------------


def validation(
    connection: duckdb.DuckDBPyConnection, prereg: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Rule 1 per adverse class, from the event validation of the official tier.

    The lift, the delay per arrival by day class and the monotone flag are the
    rows of ``official.validation_classes``: one definition for the published
    validation table and for the eligibility rule.
    """
    rows = official.validation_classes(official.load_days(connection), prereg)
    return {
        str(row["class"]): {
            "lift": row["lift"],
            "weather_days": row["weather_days"],
            "delay_per_arrival": {
                "benign": row["delay_per_arrival_benign"],
                "marginal": row["delay_per_arrival_marginal"],
                "adverse": row["delay_per_arrival_adverse"],
            },
            "monotone": bool(row["monotone"]),
        }
        for row in rows
    }


def eligibility(
    prereg: dict[str, Any],
    validated: dict[str, dict[str, Any]],
    arrivals: Panel,
    departures: Panel,
    rules: Rules,
) -> tuple[dict[str, dict[str, Any]], tuple[str, ...]]:
    """The three rules per class and the frozen set of eligible classes.

    Rules 2 and 3 run in the registered band on the study airports. A class
    whose departure estimate does not exist fails rule 3.
    """
    rule = prereg["eligibility"]
    by_ratio = Bands()
    candidates = tuple(prereg["weather"]["candidate_classes"])
    out: dict[str, dict[str, Any]] = {}
    for code, name in enumerate(_adverse_classes(prereg), start=1):
        arrival = term(
            arrivals, [code], arrivals.study & by_ratio.rows(arrivals, rule["band"])
        )
        departure = term(
            departures,
            [code],
            departures.study & by_ratio.rows(departures, rule["band"]),
        )
        treated_weeks = arrival.fit.treated_weeks if arrival else 0
        lift = validated[name]["lift"]
        passes = {
            "lift": lift is not None
            and lift >= rule["lift"]
            and bool(validated[name]["monotone"]),
            "treated_weeks": treated_weeks >= rule["treated_weeks"],
            "wind": departure is not None
            and abs(departure.fit.beta) < rule["wind_check"],
        }
        out[name] = {
            **validated[name],
            "candidate": name in candidates,
            "treated_weeks": treated_weeks,
            "departure": block([departure], [1.0], rules),
            "passes": passes,
            "eligible": name in candidates and all(passes.values()),
        }
    return out, tuple(name for name in candidates if out[name]["eligible"])


# --- L ----------------------------------------------------------------------


def l_routes(panel: Panel, code: int, bands: Bands, rows: BoolArray) -> IntArray:
    """The routes with a contributing cell of one class in both bands."""
    use = rows & ((panel.side == code) | (panel.side == CONTROL))
    size = panel.n_cells
    treated = np.bincount(
        panel.cell[use], weights=panel.flights[use] * (panel.side[use] == code),
        minlength=size,
    )  # fmt: skip
    control = np.bincount(
        panel.cell[use], weights=panel.flights[use] * (panel.side[use] == CONTROL),
        minlength=size,
    )  # fmt: skip
    contributing = use & ((treated > 0) & (control > 0))[panel.cell]
    return np.intersect1d(
        np.unique(panel.route[contributing & bands.rows(panel, "high")]),
        np.unique(panel.route[contributing & bands.rows(panel, "low")]),
    )


def l_terms(
    panel: Panel, code: int, bands: Bands, rows: BoolArray
) -> tuple[dict[str, Term | None], int]:
    """One class on the routes with a contributing cell of it in both bands.

    Returns the contrast per band on those routes, and the number of routes.
    """
    routes = l_routes(panel, code, bands, rows)
    on_routes = rows & np.isin(panel.route, routes)
    return (
        {
            band: term(panel, [code], on_routes & bands.rows(panel, band))
            for band in BANDS
        },
        len(routes),
    )


def l_primary(
    prereg: dict[str, Any],
    panel: Panel,
    eligible: Sequence[str],
    codes: dict[str, int],
    rules: Rules,
) -> dict[str, Any]:
    """L on the primary specification: class list, weights, D and its parts."""
    rule = prereg["l"]
    by_ratio = Bands()
    by_class = {
        name: l_terms(panel, codes[name], by_ratio, panel.study) for name in eligible
    }
    participating: list[str] = []
    for name in eligible:
        high, low = by_class[name][0]["high"], by_class[name][0]["low"]
        if (
            high is not None
            and low is not None
            and high.fit.treated_weeks >= rule["treated_weeks_high"]
            and low.fit.treated_weeks >= rule["treated_weeks_low"]
        ):
            participating.append(name)
    treated_high = {
        name: _require(by_class[name][0]["high"]).fit.n_treated
        for name in participating
    }
    total = sum(treated_high.values())
    weights = {name: treated_high[name] / total for name in participating}

    class_rows = []
    for name in eligible:
        terms, n_routes = by_class[name]
        class_rows.append(
            {
                "class": name,
                "participates": name in participating,
                "weight": weights.get(name),
                "routes": n_routes,
                **{band: block([terms[band]], [1.0], rules) for band in BANDS},
                "difference": block([terms["high"], terms["low"]], [1.0, -1.0], rules),
            }
        )
    assessable = len(participating) >= rule["min_classes"]
    out: dict[str, Any] = {
        "classes": participating,
        "weights": weights,
        "assessable": assessable,
        "class_rows": class_rows,
    }
    if assessable:
        terms_of = {name: by_class[name][0] for name in participating}
        out.update(l_combined(terms_of, weights, rules, bootstrap=True))
    return out


def l_combined(
    terms_of: dict[str, dict[str, Term | None]],
    weights: dict[str, float],
    rules: Rules,
    bootstrap: bool = False,
) -> dict[str, Any]:
    """``D = sum_k(w_k * (beta_k,high - beta_k,low))`` and the values behind it."""
    names = list(weights)
    high = [terms_of[name]["high"] for name in names]
    low = [terms_of[name]["low"] for name in names]
    mid = [terms_of[name]["mid"] for name in names]
    share = [weights[name] for name in names]
    return {
        "difference": block(
            [*high, *low], [*share, *(-value for value in share)], rules, bootstrap
        ),
        "high": block(high, share, rules),
        "low": block(low, share, rules),
        "mid": block(mid, share, rules),
    }


def l_contrast(
    panel: Panel,
    bands: Bands,
    rows: BoolArray,
    weights: dict[str, float],
    codes: dict[str, int],
) -> tuple[list[Term | None], list[float]]:
    """The terms of D with their coefficients: high, then low with a minus sign."""
    terms_of = {name: l_terms(panel, codes[name], bands, rows)[0] for name in weights}
    return (
        [terms_of[name][band] for band in ("high", "low") for name in weights],
        [sign * share for sign in (1.0, -1.0) for share in weights.values()],
    )


def _require(item: Term | None) -> Term:
    if item is None:
        raise ValueError("a participating class has a contrast in both bands")
    return item


# --- variants ---------------------------------------------------------------


def spec_setup(
    connection: duckdb.DuckDBPyConnection,
    prereg: dict[str, Any],
    spec: dict[str, Any],
    base: Sample,
) -> tuple[Sample, Bands, bool]:
    """One registered specification as (sample, bands, study airports only).

    A specification changes one thing against the primary one. A setting this
    function does not know raises, so that no variant runs as the primary by
    accident.
    """
    unknown = set(spec) - _SPEC_LABELS - _SPEC_SETTINGS
    if unknown:
        raise ValueError(f"unknown settings in a registered spec: {sorted(unknown)}")
    exposure, control = base.exposure, base.control
    dropped: tuple[str, ...] = ()
    if "scheme" in spec:
        exposure = f"exposure_{spec['scheme']}"
    if "exposure" in spec:
        exposure = {
            "event_hour_and_hour_before": base.exposure,
            "event_hour_only": "exposure_hour_only",
            "day_class": "day_class",
        }[spec["exposure"]]
        if spec["exposure"] == "day_class":
            control = "benign_day"
    if "control" in spec:
        control = {
            "benign_exposure_on_a_day_with_no_adverse_hour": base.control,
            "any_benign_exposure": "any_benign",
        }[spec["control"]]
    if "drop_top_date_share" in spec:
        dropped = top_adverse_dates(
            connection, prereg, float(spec["drop_top_date_share"])
        )
    bands = Bands()
    if spec.get("bands", "official_ratio") == "calendar":
        first_high, last_high = spec["high_window"]
        first_low, last_low = spec["low_window"]
        bands = Bands(
            {
                "high": (month_number(first_high), month_number(last_high)),
                "low": (month_number(first_low), month_number(last_low)),
            }
        )
    elif spec.get("bands", "official_ratio") != "official_ratio":
        raise ValueError(f"unknown band rule {spec['bands']!r}")
    airports = spec.get("airports", "study")
    if airports not in ("study", "study_and_reserve"):
        raise ValueError(f"unknown airport set {airports!r}")
    sample = Sample(exposure=exposure, control=control, dropped_dates=dropped)
    return sample, bands, airports == "study"


def top_adverse_dates(
    connection: duckdb.DuckDBPyConnection, prereg: dict[str, Any], share: float
) -> tuple[str, ...]:
    """The top ``share`` of dates by arrivals exposed to an adverse class.

    The count of dates to drop is ``ceil(share x dates with an arrival)``;
    ties go to the earlier date. Dates without an adverse arrival are kept.
    """
    rows = connection.execute(
        ADVERSE_DATES_SQL.format(adverse=_quoted(_adverse_classes(prereg)))
    ).fetchall()
    n_drop = math.ceil(share * len(rows))
    return tuple(str(day) for day, count in rows[:n_drop] if count > 0)


def evaluate(
    panel: Panel,
    bands: Bands,
    rows: BoolArray,
    eligible_codes: Sequence[int],
    l_plan: dict[str, Any],
    codes: dict[str, int],
    prereg: dict[str, Any],
    rules: Rules,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """P and L of one specification on one selection of rows.

    The class set, the L class list and the weights come from the primary
    specification (``eligible_codes`` and ``l_plan``).
    """
    p_row = block(
        [term(panel, eligible_codes, rows & bands.rows(panel, prereg["p"]["band"]))],
        [1.0],
        rules,
    )
    if not l_plan["assessable"]:
        l_row = block([], [], rules)
        l_row["reason"] = "l_not_assessable"
        return p_row, l_row
    l_row = block(*l_contrast(panel, bands, rows, l_plan["weights"], codes), rules)
    return p_row, l_row


def _variant_row(
    variant: str,
    label: str,
    role: str,
    test: str,
    row: dict[str, Any],
    above: float,
    registered: bool = True,
) -> dict[str, Any]:
    """One row of the sensitivity table.

    ``registered`` is false for a version added after the first full run
    (``docs/deviations.md``): it is reported and enters no rule.
    """
    return {
        "variant": variant,
        "label": label,
        "role": role,
        "test": test,
        "registered": registered,
        **row,
        "holds": verdicts.holds(as_estimate(row), above),
    }


def _leave_one_out_row(
    spec: dict[str, Any],
    test: str,
    rows: list[tuple[str, dict[str, Any]]],
    above: float,
) -> dict[str, Any]:
    """The range of one test over the runs that leave one study airport out."""
    estimates = [row["estimate"] for _, row in rows if row["estimable"]]
    return {
        "variant": spec["id"],
        "label": spec["label"],
        "role": "reported",
        "test": test,
        "registered": True,
        "estimate": None,
        "range_lo": min(estimates) if estimates else None,
        "range_hi": max(estimates) if estimates else None,
        "estimable": len(estimates) == len(rows) and bool(rows),
        "holds": bool(rows)
        and all(verdicts.holds(as_estimate(row), above) for _, row in rows),
        "by_airport": [
            {
                "left_out": icao,
                "estimate": row["estimate"],
                "ci_lo": row["ci_lo"],
                "ci_hi": row["ci_hi"],
                "n_treated": row["n_treated"],
                "treated_weeks": row["treated_weeks"],
                "publishable": row["publishable"],
            }
            for icao, row in rows
        ],
    }


# --- versions added after the first full run ---------------------------------

# Labels of the versions added after the first full run. They are printed as
# written, so they use the words of the page (busy months are the high-load
# band) and say that the version was added.
ADDED: Final = "Added check: "

# (variant, label). ISO weeks are the registered cluster. Cells are nested in
# calendar months, so a month is the narrowest cluster that never splits a cell.
# A week cuts across cells, and its variance leaves out what the weeks of a cell
# share through their common control flights.
CLUSTERS: Final = (
    ("cluster_2week", f"{ADDED}clusters of two weeks in place of one"),
    ("cluster_month", f"{ADDED}clusters of calendar months in place of weeks"),
)
PERIOD_BEFORE: Final = "high_band_before_shock"
PERIOD_AFTER: Final = "high_band_after_shock"
PERIOD_DIFFERENCE: Final = "high_band_before_minus_after"
BEFORE_LOW: Final = "high_before_shock_minus_low"
# The contrast that leaves out the busy months from before the shock. What is
# left on the busy side comes one to two years after the quiet months.
SAME_ERA: Final = "high_after_shock_minus_low"
SAME_ERA_MONTH: Final = "high_after_shock_minus_low_cluster_month"
NET_OF_PLACEBO: Final = "difference_net_of_placebo"
SAME_ERA_NET: Final = "high_after_shock_minus_low_net_of_placebo"
# The placebo of the busy months, on each side of the shock (roles).
PLACEBO_BEFORE: Final = "placebo_before_shock"
PLACEBO_AFTER: Final = "placebo_after_shock"
MORE_DRAWS: Final = "more_bootstrap_draws"
DRAWS_FACTOR: Final = 10
COMMON_ROUTES: Final = "routes_common_to_classes"
ALL_ROUTE_WEIGHTS: Final = "weights_on_all_routes"
# How a class is named in a label.
CLASS_WORDS: Final = {
    "thunderstorm": "thunderstorms",
    "snow_ice": "snow or ice",
    "low_visibility": "low visibility",
    "strong_wind": "strong wind",
}


def cluster_labels(panel: Panel, variant: str) -> IntArray:
    """The cluster of every panel row under one of ``CLUSTERS``."""
    if variant == "cluster_2week":
        return week_number(panel.week) // 2
    if variant == "cluster_month":
        return panel.month
    raise ValueError(f"unknown cluster variant {variant!r}")


def cluster_rows(
    panel: Panel,
    eligible_codes: Sequence[int],
    l_plan: dict[str, Any],
    codes: dict[str, int],
    prereg: dict[str, Any],
    rules: Rules,
) -> list[dict[str, Any]]:
    """P and L of the primary specification under wider clusters.

    The estimates are those of the primary specification. Only the variance
    changes: ``treated_weeks`` then counts treated clusters, and the interval
    is the t interval (no bootstrap).
    """
    rows = []
    for variant, label in CLUSTERS:
        wider = replace(panel, week=cluster_labels(panel, variant))
        p_row, l_row = evaluate(
            wider, Bands(), wider.study, eligible_codes, l_plan, codes, prereg, rules
        )
        for test, row in (("P", p_row), ("L", l_row)):
            above = float(prereg[test.lower()]["interval_above"])
            rows.append(
                _variant_row(variant, label, "reported", test, row, above, False)
            )
    return rows


def period_rows(
    panel: Panel,
    eligible_codes: Sequence[int],
    l_plan: dict[str, Any],
    codes: dict[str, int],
    prereg: dict[str, Any],
    rules: Rules,
) -> list[dict[str, Any]]:
    """The high-load band split at the end of the registered pre-shock window.

    Two pooled gaps (P on the high-band months up to the end of the window,
    and on those after it) and their class-standardised difference, built as
    L is: the classes and weights of L, on routes with a contributing cell in
    both periods. Load band and calendar move together in this data, and this
    is the one contrast of periods that holds the band fixed.
    """
    first, last = (month_number(month) for month in prereg["crossq"]["window"])
    periods = Bands(
        {
            "high": (first, last),
            "low": (next_month(last), month_number(prereg["period"]["last_month"])),
        }
    )
    high = panel.study & Bands().rows(panel, "high")
    p_above = float(prereg["p"]["interval_above"])
    l_above = float(prereg["l"]["interval_above"])
    start, end = prereg["crossq"]["window"]
    rows = []
    for variant, label, period in (
        (PERIOD_BEFORE, f"{ADDED}busy months from {start} to {end} only", "high"),
        (PERIOD_AFTER, f"{ADDED}busy months after {end} only", "low"),
    ):
        found = block(
            [term(panel, eligible_codes, high & periods.rows(panel, period))],
            [1.0],
            rules,
        )
        rows.append(
            _variant_row(variant, label, "reported", "P", found, p_above, False)
        )
    _, difference = evaluate(
        panel, periods, high, eligible_codes, l_plan, codes, prereg, rules
    )
    rows.append(
        _variant_row(
            PERIOD_DIFFERENCE,
            f"{ADDED}inside busy months, {start} to {end} minus later months",
            "reported",
            "L",
            difference,
            l_above,
            False,
        )
    )
    return rows


def high_band_only(panel: Panel, prereg: dict[str, Any], after: bool) -> Panel:
    """The panel with the high band cut to one side of the shock.

    ``after`` keeps the high-band months after the registered pre-shock window,
    otherwise those up to its end. The other high-band rows lose their band.
    The low band is untouched.
    """
    end = month_number(prereg["crossq"]["window"][1])
    other = (panel.month <= end) if after else (panel.month > end)
    dropped = Bands().rows(panel, "high") & other
    return replace(panel, band=np.where(dropped, -1, panel.band))


def pooled_placebo_sides(shifted: Panel, eligible_codes: Sequence[int]) -> Panel:
    """The placebo panel with every side outside the pool on the control side.

    This is what ``rest_is_control`` does for the pooled placebo, written into
    the panel so that a contrast per class keeps the same control flights and
    leaves the other pooled class out.
    """
    inside = np.isin(shifted.side, list(eligible_codes))
    return replace(shifted, side=np.where(inside, shifted.side, CONTROL))


def contrast_rows(
    panel: Panel,
    shifted: Panel,
    eligible_codes: Sequence[int],
    l_plan: dict[str, Any],
    codes: dict[str, int],
    prereg: dict[str, Any],
    rules: Rules,
) -> list[dict[str, Any]]:
    """D read in other ways, with the classes and weights of L.

    - The busy months of each side of the shock against the quiet months. The
      row of the later ones leaves out the pre-shock months and still compares
      different calendar months, at the airports whose traffic came back. It is
      also given with month clusters and per class.
    - D, and the contrast with the later busy months, minus the same contrast
      of the placebo flights (``shifted``), with one variance from the combined
      week scores, for the weighted sum and per class.
    - The two sample choices the plan leaves open: routes common to every
      class, and weights counted on all routes.
    - P and D with ``DRAWS_FACTOR`` times the registered bootstrap draws.
    """
    above = {test: float(prereg[test.lower()]["interval_above"]) for test in "PL"}
    end = str(prereg["crossq"]["window"][1])
    bands = Bands()
    out: list[dict[str, Any]] = []

    def add(variant: str, label: str, row: dict[str, Any], test: str = "L") -> None:
        out.append(
            _variant_row(
                variant, ADDED + label, "reported", test, row, above[test], False
            )
        )

    more = replace(rules, draws=rules.draws * DRAWS_FACTOR)
    draws = f"{more.draws:,} bootstrap draws in place of {rules.draws:,}"
    p_rows = panel.study & bands.rows(panel, prereg["p"]["band"])
    add(
        MORE_DRAWS,
        draws,
        block([term(panel, eligible_codes, p_rows)], [1.0], more, True),
        "P",
    )
    if not l_plan["assessable"]:
        return out
    weights = l_plan["weights"]
    placebo = pooled_placebo_sides(shifted, eligible_codes)

    def contrast(
        of: Panel, mix: dict[str, float] = weights, rows: BoolArray | None = None
    ) -> tuple[list[Term | None], list[float]]:
        return l_contrast(of, bands, of.study if rows is None else rows, mix, codes)

    def net(of: Panel, minus: Panel, mix: dict[str, float] = weights) -> dict[str, Any]:
        terms, shares = contrast(of, mix)
        null_terms, null_shares = contrast(minus, mix)
        return block(
            [*terms, *null_terms], [*shares, *(-value for value in null_shares)], rules
        )

    later = high_band_only(panel, prereg, after=True)
    same_era = f"busy months after {end} minus quiet months"
    add(MORE_DRAWS, draws, block(*contrast(panel), more, True))
    add(
        BEFORE_LOW,
        f"busy months up to {end} minus quiet months",
        block(*contrast(high_band_only(panel, prereg, after=False)), rules),
    )
    add(SAME_ERA, same_era, block(*contrast(later), rules))
    by_month = replace(later, week=cluster_labels(later, "cluster_month"))
    add(
        SAME_ERA_MONTH,
        f"{same_era}, clusters of calendar months",
        block(*contrast(by_month), rules),
    )
    for name in weights:
        add(
            f"{SAME_ERA}_{name}",
            f"{same_era}, {CLASS_WORDS.get(name, name)} alone",
            block(*contrast(later, {name: 1.0}), rules),
        )
    later_placebo = high_band_only(placebo, prereg, after=True)
    of_placebo = "minus the same difference of the placebo"
    add(NET_OF_PLACEBO, f"the difference {of_placebo}", net(panel, placebo))
    add(SAME_ERA_NET, f"{same_era}, {of_placebo}", net(later, later_placebo))
    for name in weights:
        alone = f"{CLASS_WORDS.get(name, name)} alone"
        add(
            f"{NET_OF_PLACEBO}_{name}",
            f"the difference {of_placebo}, {alone}",
            net(panel, placebo, {name: 1.0}),
        )
        add(
            f"{SAME_ERA_NET}_{name}",
            f"{same_era}, {of_placebo}, {alone}",
            net(later, later_placebo, {name: 1.0}),
        )
    routes = [l_routes(panel, codes[name], bands, panel.study) for name in weights]
    common = routes[0]
    for found in routes[1:]:
        common = np.intersect1d(common, found)
    add(
        COMMON_ROUTES,
        "only routes that serve every kind of weather",
        block(*contrast(panel, rows=panel.study & np.isin(panel.route, common)), rules),
    )
    treated = {
        name: _require(
            term(panel, [codes[name]], panel.study & bands.rows(panel, "high"))
        ).fit.n_treated
        for name in weights
    }
    total = sum(treated.values())
    add(
        ALL_ROUTE_WEIGHTS,
        "weights of the kinds of weather counted on every route",
        block(
            *contrast(panel, {name: count / total for name, count in treated.items()}),
            rules,
        ),
    )
    return out


def l_placebo(
    shifted: Panel,
    eligible_codes: Sequence[int],
    l_plan: dict[str, Any],
    codes: dict[str, int],
    rules: Rules,
) -> dict[str, Any]:
    """The placebo built as L is: classes and weights of L, routes in both bands."""
    if not l_plan["assessable"]:
        return {}
    placebo = pooled_placebo_sides(shifted, eligible_codes)
    terms_of = {
        name: l_terms(placebo, codes[name], Bands(), placebo.study)[0]
        for name in l_plan["weights"]
    }
    return l_combined(terms_of, l_plan["weights"], rules)


# --- counts and capture -----------------------------------------------------


def sample_counts(
    connection: duckdb.DuckDBPyConnection,
    prereg: dict[str, Any],
    study: Sequence[str],
) -> tuple[dict[str, Any], dict[str, int]]:
    """Arrivals by band and by what the primary design does with them.

    Returns the study totals and the number of arrivals per airport.
    """
    rows = connection.execute(
        COUNTS_SQL.format(
            adverse=_quoted(_adverse_classes(prereg)), control=_clear_day(prereg)
        )
    ).fetchall()
    per_airport: dict[str, int] = {}
    by_band: dict[str, dict[str, int]] = {band: {} for band in BANDS}
    for icao, band, category, flights in rows:
        per_airport[icao] = per_airport.get(icao, 0) + int(flights)
        if icao in study:
            by_band[band][category] = by_band[band].get(category, 0) + int(flights)
    return (
        {
            "arrivals": sum(per_airport.get(icao, 0) for icao in study),
            "by_band": by_band,
        },
        per_airport,
    )


def capture(
    connection: duckdb.DuckDBPyConnection, prereg: dict[str, Any], study: Sequence[str]
) -> dict[str, Any]:
    """C per airport: capture in the baseline and the last year, and the raw ratio.

    ``ratio_opensky_raw`` is the last year's movements seen by the receivers
    over the baseline year's, the figure that raw counts would have published.
    ``k_raw`` counts the study airports that it puts above their baseline.
    """
    first, last = int(prereg["baseline"]["year"]), int(prereg["r"]["annual_year"])
    seen: dict[str, dict[int, tuple[float, float]]] = {}
    for icao, year, opensky, covered in connection.execute(CAPTURE_SQL).fetchall():
        seen.setdefault(str(icao), {})[int(year)] = (float(opensky), float(covered))

    def ratio(numerator: float, denominator: float) -> float | None:
        return numerator / denominator if denominator > 0 else None

    airports: list[dict[str, Any]] = []
    for icao, years in sorted(seen.items()):
        base, final = years.get(first, (0.0, 0.0)), years.get(last, (0.0, 0.0))
        airports.append(
            {
                "icao": icao,
                f"capture_{first}": ratio(*base),
                f"capture_{last}": ratio(*final),
                f"ratio_opensky_raw_{last}": ratio(final[0], base[0]),
            }
        )
    raw = {row["icao"]: row[f"ratio_opensky_raw_{last}"] for row in airports}
    return {
        "airports": airports,
        "k_raw": sum(1 for icao in study if (raw.get(icao) or 0.0) > 1.0),
    }


# --- the whole analysis -----------------------------------------------------


def analyse(
    connection: duckdb.DuckDBPyConnection,
    prereg: dict[str, Any],
    draws: int | None = None,
    timings: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Every flight analysis of the plan, from the marts of one tier.

    ``draws`` overrides the registered number of bootstrap draws. ``timings``
    receives the seconds per stage. The result holds no clock.
    """
    started = time.perf_counter()

    def lap(stage: str) -> None:
        nonlocal started
        now = time.perf_counter()
        if timings is not None:
            timings[stage] = timings.get(stage, 0.0) + now - started
        started = now

    rules = Rules(
        level=float(prereg["inference"]["level"]),
        min_flights=int(prereg["inference"]["min_flights_published"]),
        draws=int(draws or prereg["inference"]["bootstrap_draws"]),
        seed=int(prereg["inference"]["seed"]),
    )
    classes = _adverse_classes(prereg)
    codes = {name: code for code, name in enumerate(classes, start=1)}
    hubs = [(str(i), str(r)) for i, r in connection.execute(HUBS_SQL).fetchall()]
    study = [icao for icao, role in hubs if role == "study"]
    by_ratio = Bands()
    primary = Sample(exposure=f"exposure_{prereg['primary']['scheme']}")
    panels: dict[Sample, Panel] = {}

    def panel_of(sample: Sample) -> Panel:
        if sample not in panels:
            panels[sample] = load_panel(connection, prereg, sample)
        return panels[sample]

    arrivals = panel_of(primary)
    departures = panel_of(Sample(hub_role="departure", exposure=primary.exposure))
    lap("read_panels")

    # 1. Eligibility, once. The set is frozen from here on.
    classes_out, eligible = eligibility(
        prereg, validation(connection, prereg), arrivals, departures, rules
    )
    eligible_codes = tuple(codes[name] for name in eligible)
    lap("eligibility")

    # 2. P, with the week bootstrap.
    p_band = prereg["p"]["band"]
    p_rows = arrivals.study & by_ratio.rows(arrivals, p_band)
    p_term = term(arrivals, eligible_codes, p_rows)
    p_row = block([p_term], [1.0], rules, True)
    # The variance treats ISO weeks as independent. The correlation between
    # the scores of adjacent weeks is reported beside P as the check on that.
    lag1_r, lag1_pairs = (
        (float("nan"), 0) if p_term is None else week_lag1([p_term], [1.0])
    )
    clustering = {
        "cluster": str(prereg["inference"]["cluster"]),
        "weeks": 0 if p_term is None else len(p_term.fit.weeks),
        "week_lag1_r": lag1_r,
        "week_lag1_pairs": lag1_pairs,
    }
    lap("p")

    # 3. Placebo among control flights, and the gaps per class, band and role.
    lag = int(prereg["placebo"]["lag_days"])
    shifted = panel_of(Sample(exposure=f"exposure_plus{lag}d", placebo=True))
    shifted_terms = {
        band: term(
            shifted,
            eligible_codes,
            shifted.study & by_ratio.rows(shifted, band),
            rest_is_control=True,
        )
        for band in BANDS
    }
    placebo = block([shifted_terms[p_band]], [1.0], rules)
    placebo["passes"] = bool(p_row["estimable"]) and verdicts.placebo_passes(
        float(p_row["estimate"] or 0.0),
        as_estimate(placebo),
        bound=prereg["placebo"]["bound"],
        min_margin=prereg["placebo"]["min_margin"],
    )
    # The registered placebo is the one above, in the band of P, and it alone
    # enters the rule of P. The same contrast in the other bands, and high
    # minus low, are reported beside the comparison of busy and quiet months.
    placebo_bands = {
        band: block([shifted_terms[band]], [1.0], rules)
        for band in BANDS
        if band != p_band
    }
    placebo_bands["difference"] = block(
        [shifted_terms["high"], shifted_terms["low"]], [1.0, -1.0], rules
    )
    # The other reading of its control side: only flights whose later weather is
    # benign. Reported, outside the rule.
    benign_only = panel_of(
        Sample(exposure=f"exposure_plus{lag}d", placebo=True, placebo_benign_only=True)
    )
    placebo_benign = {
        band: block(
            [
                term(
                    benign_only,
                    eligible_codes,
                    benign_only.study & by_ratio.rows(benign_only, band),
                )
            ],
            [1.0],
            rules,
        )
        for band in BANDS
    }
    # The registered placebo on each side of the shock. Reported.
    placebo_periods = {
        role: block(
            [
                term(
                    side,
                    eligible_codes,
                    side.study & by_ratio.rows(side, "high"),
                    rest_is_control=True,
                )
            ],
            [1.0],
            rules,
        )
        for role, side in (
            (PLACEBO_BEFORE, high_band_only(shifted, prereg, after=False)),
            (PLACEBO_AFTER, high_band_only(shifted, prereg, after=True)),
        )
    }
    gaps = []
    scopes = [("pooled", eligible_codes), *((name, (codes[name],)) for name in classes)]
    for scope, scope_codes in scopes:
        for band in BANDS:
            for role, panel in (("arrival", arrivals), ("departure", departures)):
                rows = panel.study & by_ratio.rows(panel, band)
                gaps.append(
                    {
                        "scope": scope,
                        "band": band,
                        "role": role,
                        **block([term(panel, scope_codes, rows)], [1.0], rules),
                    }
                )
    lap("placebo_and_gaps")

    # 4. L on the primary specification.
    l_out = l_primary(prereg, arrivals, eligible, codes, rules)
    placebo_l = l_placebo(shifted, eligible_codes, l_out, codes, rules)
    # The check on independent weeks, for D.
    lag1_r, lag1_pairs = float("nan"), 0
    if l_out["assessable"]:
        lag1_r, lag1_pairs = week_lag1(
            *l_contrast(arrivals, by_ratio, arrivals.study, l_out["weights"], codes)
        )
    clustering |= {
        "difference_week_lag1_r": lag1_r,
        "difference_week_lag1_pairs": lag1_pairs,
    }
    lap("l")

    # 5. Registered variants.
    p_above = float(prereg["p"]["interval_above"])
    l_above = float(prereg["l"]["interval_above"])
    primary_l = l_out.get("difference")
    if primary_l is None:
        primary_l = block([], [], rules)
        primary_l["reason"] = "l_not_assessable"
    primary_spec = prereg["primary"]
    variants = [
        _variant_row(
            primary_spec["id"], "Primary specification", "decision", "P", p_row, p_above
        ),
        _variant_row(
            primary_spec["id"],
            "Primary specification",
            "decision",
            "L",
            primary_l,
            l_above,
        ),
    ]
    decision_p: list[verdicts.Estimate | None] = []
    decision_l: list[verdicts.Estimate | None] = []
    for spec in prereg["decision_specs"]:
        sample, bands, study_only = spec_setup(connection, prereg, spec, primary)
        panel = panel_of(sample)
        rows = panel.study if study_only else np.ones(len(panel.cell), dtype=np.bool_)
        p_alt, l_alt = evaluate(
            panel, bands, rows, eligible_codes, l_out, codes, prereg, rules
        )
        decision_p.append(as_estimate(p_alt))
        decision_l.append(as_estimate(l_alt))
        variants.append(
            _variant_row(spec["p_id"], spec["label"], "decision", "P", p_alt, p_above)
        )
        variants.append(
            _variant_row(spec["l_id"], spec["label"], "decision", "L", l_alt, l_above)
        )
        lap(f"variant {spec['name']}")
    for spec in prereg["reported_specs"]:
        if spec["needs"] != "flights":
            continue
        sample, bands, study_only = spec_setup(connection, prereg, spec, primary)
        panel = panel_of(sample)
        rows = panel.study if study_only else np.ones(len(panel.cell), dtype=np.bool_)
        if spec.get("leave_one_out"):
            left_p, left_l = [], []
            for hub, (icao, role) in enumerate(hubs):
                if role != "study":
                    continue
                p_alt, l_alt = evaluate(
                    panel,
                    bands,
                    rows & (panel.hub != hub),
                    eligible_codes,
                    l_out,
                    codes,
                    prereg,
                    rules,
                )
                left_p.append((icao, p_alt))
                left_l.append((icao, l_alt))
            variants.append(_leave_one_out_row(spec, "P", left_p, p_above))
            variants.append(_leave_one_out_row(spec, "L", left_l, l_above))
            lap(f"variant {spec['id']}")
            continue
        p_alt, l_alt = evaluate(
            panel, bands, rows, eligible_codes, l_out, codes, prereg, rules
        )
        variants.append(
            _variant_row(spec["id"], spec["label"], "reported", "P", p_alt, p_above)
        )
        variants.append(
            _variant_row(spec["id"], spec["label"], "reported", "L", l_alt, l_above)
        )
        lap(f"variant {spec['id']}")

    # Versions added after the first full run, outside every rule.
    variants += cluster_rows(arrivals, eligible_codes, l_out, codes, prereg, rules)
    variants += period_rows(arrivals, eligible_codes, l_out, codes, prereg, rules)
    variants += contrast_rows(
        arrivals, shifted, eligible_codes, l_out, codes, prereg, rules
    )
    lap("added variants")

    # 6. Verdicts of the two confirmatory tests, in their fixed order.
    p_rule, l_rule = prereg["p"], prereg["l"]
    n_hold_p = verdicts.count_holding(decision_p, p_above)
    n_hold_l = verdicts.count_holding(decision_l, l_above)
    p_verdict, p_reason = verdicts.verdict_p(
        len(eligible),
        as_estimate(p_row),
        bool(placebo["passes"]),
        n_hold_p,
        min_estimate=p_rule["min_estimate"],
        interval_above=p_rule["interval_above"],
        negligible_band=p_rule["negligible_band"],
        alternatives_required=p_rule["alternatives_required"],
    )
    l_verdict = verdicts.verdict_l(
        p_verdict,
        len(l_out["classes"]),
        as_estimate(primary_l),
        n_hold_l,
        min_classes=l_rule["min_classes"],
        min_estimate=l_rule["min_estimate"],
        interval_above=l_rule["interval_above"],
        no_band=l_rule["no_band"],
        alternatives_required=l_rule["alternatives_required"],
    )

    # 7. Per airport: H, the ledger on the day exposure, and the input of Q.
    counts, arrivals_per_airport = sample_counts(connection, prereg, study)
    day_spec = next(
        spec for spec in prereg["reported_specs"] if spec.get("exposure") == "day_class"
    )
    by_day = panel_of(spec_setup(connection, prereg, day_spec, primary)[0])
    # The ledger sets this gap beside the ground delay G, whose adverse days are
    # those of all four adverse classes: the same days are used here.
    ledger_codes = tuple(codes.values())
    # The same two gaps on days of the pooled classes alone, the ones that passed
    # the departure check: the air gap over all four classes can hold upper wind.
    # A day of another adverse class is then on neither side.
    ground_pooled = {
        str(row["scope"]): row
        for row in official.ground(official.load_days(connection), prereg, eligible)
        if row["band"] == "high"
    }
    first_month, last_month = prereg["crossq"]["window"]
    window = Bands({"high": (month_number(first_month), month_number(last_month))})
    # The pooled gap of an airport mixes its kinds of weather in the shares
    # they have there. The standardised gap gives every airport the classes
    # and weights of L, so that airports are compared on one mix.
    mix = l_out["weights"] if l_out["assessable"] else {}
    airports: list[dict[str, Any]] = []
    pre_shock: list[crossq.AirportGap] = []
    pre_shock_mix: list[crossq.AirportGap] = []
    for hub, (icao, role) in enumerate(hubs):
        here = arrivals.hub == hub
        gap = block(
            [term(arrivals, eligible_codes, here & by_ratio.rows(arrivals, "high"))],
            [1.0],
            rules,
        )
        busy_days = (by_day.hub == hub) & by_ratio.rows(by_day, "high")
        day_gap, day_gap_pooled = (
            block([term(by_day, day_codes, busy_days)], [1.0], rules)
            for day_codes in (ledger_codes, eligible_codes)
        )
        before = block(
            [term(arrivals, eligible_codes, here & window.rows(arrivals, "high"))],
            [1.0],
            rules,
        )
        pre_shock.append(
            crossq.AirportGap(
                icao=icao,
                study=role == "study",
                estimate=before["estimate"],
                se=before["se"],
                n_treated=float(before["n_treated"]),
            )
        )
        gap_mix, before_mix = (
            standardised(
                [term(arrivals, [codes[name]], here & rows) for name in mix],
                list(mix.values()),
                rules,
            )
            for rows in (by_ratio.rows(arrivals, "high"), window.rows(arrivals, "high"))
        )
        # The registered minimum of Q, asked of every class of the mix.
        pre_shock_mix.append(
            crossq.AirportGap(
                icao=icao,
                study=role == "study",
                estimate=before_mix["estimate"],
                se=before_mix["se"],
                n_treated=float(before_mix["min_class_treated"]),
            )
        )
        airports.append(
            {
                "icao": icao,
                "role": role,
                "n_arrivals": arrivals_per_airport.get(icao, 0),
                "penalty": gap,
                "penalty_shrunk": None,
                "penalty_standardised": gap_mix,
                "air_day": day_gap,
                "air_day_pooled": day_gap_pooled,
                "ground_day_pooled": ground_pooled.get(icao),
            }
        )
    ranked = [
        row
        for row in airports
        if row["role"] == "study"
        and row["penalty"]["estimable"]
        and row["penalty"]["publishable"]
    ]
    shrinkage = inference.shrink(
        [row["penalty"]["estimate"] for row in ranked],
        [row["penalty"]["se"] for row in ranked],
    )
    for row, value in zip(ranked, shrinkage.shrunk, strict=True):
        row["penalty_shrunk"] = float(value)
    # How much of the ranking is the mix of weather: the airports with both
    # gaps, the reliability of the standardised one and the rank correlation
    # between the two.
    both = [
        row
        for row in ranked
        if row["penalty_standardised"]["estimable"]
        and row["penalty_standardised"]["publishable"]
    ]
    pooled_gaps = [row["penalty"]["estimate"] for row in both]
    mix_gaps = [row["penalty_standardised"]["estimate"] for row in both]
    mix_errors = [row["penalty_standardised"]["se"] for row in both]
    comparable = len(both) >= 3 and len(set(pooled_gaps)) > 1 and len(set(mix_gaps)) > 1
    h_out = {
        "n_airports": len(ranked),
        "mean": shrinkage.mean,
        "tau2": shrinkage.tau2,
        "reliability": shrinkage.reliability,
        "ranking_published": bool(
            shrinkage.reliability >= float(prereg["h"]["reliability"])
        ),
        "standardised": {
            "weights": dict(mix),
            "n_airports": len(both),
            "reliability": inference.shrink(mix_gaps, mix_errors).reliability,
            "rank_correlation": float(stats.spearmanr(pooled_gaps, mix_gaps).statistic)
            if comparable
            else float("nan"),
        },
    }
    lap("airports")

    q_out = crossq.analyse(
        connection, pre_shock, prereg, pre_shock_mix if mix else None
    )
    capture_out = capture(connection, prereg, study)
    lap("crossq_and_capture")

    results: dict[str, Any] = _plain(
        {
            "specification": {
                "bootstrap_draws": rules.draws,
                "seed": rules.seed,
                "level": rules.level,
                "study_airports": study,
                "reserve_airports": [icao for icao, role in hubs if role != "study"],
            },
            "counts": counts,
            "eligibility": classes_out,
            "eligible_classes": list(eligible),
            "p": p_row,
            "clustering": clustering,
            "placebo": placebo,
            "placebo_bands": placebo_bands,
            "placebo_benign_only": placebo_benign,
            "placebo_periods": placebo_periods,
            "placebo_l": placebo_l,
            "gaps": gaps,
            "l": l_out,
            "variants": variants,
            "verdicts": {
                "p": p_verdict,
                "p_reason": p_reason,
                "l": l_verdict,
                "q": q_out["verdict"],
                "q_direction": q_out["direction"],
                "n_holding_p": n_hold_p,
                "n_holding_l": n_hold_l,
            },
            "airports": airports,
            "h": h_out,
            "crossq": q_out,
            "capture": capture_out,
        }
    )
    return results


def _plain(value: Any) -> Any:
    """Numpy scalars to Python, NaN and infinities to None, for JSON."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_plain(item) for item in value.tolist()]
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, float | np.floating):
        number = float(value)
        return number if math.isfinite(number) else None
    return value


def run(tier: str, draws: int | None) -> int:
    """CLI entry of ``headwind analyse`` for the tiers that hold flights."""
    prereg = load_prereg()
    timings: dict[str, float] = {}
    connection = config.connect(tier, read_only=True)
    try:
        results = analyse(connection, prereg, draws, timings)
    finally:
        connection.close()
    path = config.paths(tier).analysis / RESULT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(results, indent=1, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, path)
    for stage, seconds in timings.items():
        print(f"headwind: analyse flights, {stage}: {seconds:.1f} s", file=sys.stderr)
    verdict = results["verdicts"]
    print(
        f"headwind: analyse flights ({tier}) P {verdict['p']}, L {verdict['l']}, "
        f"Q {verdict['q']}, total {sum(timings.values()):.1f} s",
        file=sys.stderr,
        flush=True,
    )
    return 0
