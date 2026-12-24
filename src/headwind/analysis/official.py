"""The analyses that need no flight row: selection audit, R, V and G.

Everything here is computed from EUROCONTROL counts and delay minutes and from
METAR day classes, so the official tier can rebuild it from the committed
reference files.

- Selection audit: the ranked airports with the rule's inputs and outcome.
- R, recovery: monthly ratio to the same month of the baseline year, the
  annual ratio of the registered year (also against 2018 and against the 2018
  to 2019 mean), the trough month, and the first month from the trough whose
  trailing ratio reaches the registered level.
- V, event validation, per adverse day class on the study airports over all
  months: lift of weather-coded delay minutes, delay per arrival on benign,
  marginal and class days, days and ISO weeks holding the class, and the
  share of weather-coded minutes that falls on days flagged with the class.
- G, ground delay: the within-cell estimator of ``estimator.py`` with unit =
  arrival carrying the all-cause delay per arrival of its airport-day, cell =
  airport x year-month, adverse against benign days, clusters = ISO weeks.
  A day is weighted by its arrivals. Adverse days are those of all four
  adverse classes, eligible for the pooled flight estimates or not.
  Pooled over the study airports and per airport, by load band.

Airport-years outside the weather analysis (too many hours without a report)
are left out of V and of the G contrast.

``run`` writes four result files: ``selection.json``, ``recovery.json``,
``validation.json`` and ``ground.json``. They are byte-stable: rows in a fixed
order, sorted keys, numbers rounded to 4 decimals, no clock.
"""

from __future__ import annotations

import json
import math
import os
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
from numpy.typing import NDArray

from headwind import config
from headwind.analysis import estimator, inference

# --- mart reads --------------------------------------------------------------
# Every statement that reads the database is one of the constants in this
# block. Tables and columns follow the published contract of the marts.

# Ranked airports for the selection audit: the largest by 2019 movements, in
# scope or out, plus every study and reserve airport. The airport dimension
# holds study and reserve airports only, so any other row has no IATA code and
# is labelled with the airport name of the official file.
SELECTION_SQL = """
select
    ranked.icao,
    airport.iata,
    coalesce(airport.city_label, ranked.airport_name) as city,
    ranked.state_name as country,
    ranked.movements_2019,
    ranked.days_2019,
    ranked.min_month_ratio,
    ranked.max_month_ratio,
    ranked.in_scope,
    ranked.passes_continuity,
    ranked.rank_eligible,
    ranked.role,
    ranked.reason
from main.int_airports_ranked as ranked
left join main.dim_airport as airport
    on ranked.icao = airport.icao
where ranked.rank_all <= ? or ranked.role <> 'none'
order by ranked.rank_all
"""

AIRPORT_MONTHS_SQL = """
select
    icao,
    year_month,
    year,
    official_movements,
    movements_2018,
    movements_2019,
    baseline_movements,
    baseline_year,
    ratio_to_baseline,
    load_band
from main.mart_airport_month
order by icao, year_month
"""

# One row per airport-day. The order fixes the order of every sum, so two runs
# on the same database give the same bits.
AIRPORT_DAYS_SQL = """
select
    day.icao,
    airport.role,
    coverage.in_weather_analysis,
    day.year_month,
    day.iso_year_week,
    day.day_class,
    day.load_band,
    day.arrivals,
    day.delay_total_min,
    day.delay_weather_min
from main.mart_airport_day as day
inner join main.dim_airport as airport
    on day.icao = airport.icao
inner join main.mart_weather_coverage as coverage
    on day.icao = coverage.icao and day.year = coverage.year
order by day.icao, day.flight_date
"""

WEATHER_COVERAGE_SQL = """
select
    icao,
    year,
    share_unknown,
    in_weather_analysis,
    share_thunderstorm,
    share_snow_ice,
    share_low_visibility,
    share_strong_wind,
    share_marginal,
    share_benign
from main.mart_weather_coverage
order by icao, year
"""

# --- end of mart reads -------------------------------------------------------

FILES = ("selection.json", "recovery.json", "validation.json", "ground.json")
SELECTION_RANKS = 30  # ranks shown in the selection audit
BANDS = ("all", "high", "mid", "low")
POOLED = "pooled"
DECIMALS = 4
CHECK_TOLERANCE = 1e-6

SELECTION_COLUMNS = (
    "icao",
    "iata",
    "city",
    "country",
    "movements_2019",
    "days_2019",
    "min_month_ratio",
    "max_month_ratio",
    "in_scope",
    "passes_continuity",
    "rank_eligible",
    "role",
    "reason",
)
MONTH_COLUMNS = (
    "icao",
    "month",
    "year",
    "official_movements",
    "movements_2018",
    "movements_2019",
    "baseline_movements",
    "baseline_year",
    "ratio",
    "load_band",
)
MONTHLY_KEYS = (
    "icao",
    "month",
    "official_movements",
    "baseline_movements",
    "baseline_year",
    "ratio",
    "load_band",
)
COVERAGE_COLUMNS = (
    "icao",
    "year",
    "unknown_share",
    "in_weather_analysis",
    "share_thunderstorm",
    "share_snow_ice",
    "share_low_visibility",
    "share_strong_wind",
    "share_marginal",
    "share_benign",
)

Row = dict[str, Any]
Payload = list[Row] | dict[str, list[Row]]
Prereg = Mapping[str, Any]


@dataclass(frozen=True)
class Days:
    """The airport-day table as aligned arrays, sorted by airport and date."""

    icao: NDArray[np.str_]
    study: NDArray[np.bool_]  # the airport is a study airport
    in_weather: NDArray[np.bool_]  # the airport-year is inside the weather analysis
    year_month: NDArray[np.str_]
    week: NDArray[np.int64]  # ISO year x 100 + ISO week
    day_class: NDArray[np.str_]
    band: NDArray[np.str_]  # load band of the airport-month
    arrivals: NDArray[np.float64]
    delay: NDArray[np.float64]  # all-cause ATFM arrival delay minutes
    weather_delay: NDArray[np.float64]  # weather-coded minutes


def _say(message: str) -> None:
    print(f"headwind: {message}", file=sys.stderr, flush=True)


def load_prereg() -> dict[str, Any]:
    """The registered thresholds, read from ``analysis/prereg.toml``."""
    path = config.root() / "analysis" / "prereg.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    """A ratio, or None when a side is missing or the denominator is 0."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    return float(numerator) / float(denominator)


def _total(values: Sequence[float | None]) -> float | None:
    """The sum, or None when a value is missing: no partial total is reported."""
    total = 0.0
    for value in values:
        if value is None:
            return None
        total += value
    return total


# --- selection audit ----------------------------------------------------------


def selection(connection: duckdb.DuckDBPyConnection) -> list[Row]:
    """Ranked airports with the inputs and the outcome of the selection rule."""
    rows = connection.execute(SELECTION_SQL, [SELECTION_RANKS]).fetchall()
    return [dict(zip(SELECTION_COLUMNS, row, strict=True)) for row in rows]


# --- R: recovery --------------------------------------------------------------


def _first_recovered_month(
    months: Sequence[Row], trough: int, window: int, level: float
) -> str | None:
    """First month whose trailing ratio reaches ``level``, counted from the trough.

    The trailing ratio of a month is the official movements of that month and
    of the ``window - 1`` months before it over the baseline movements of the
    same months. A window never reaches back before the trough month, so the
    months before the shock cannot count as a recovery.
    """
    for last in range(trough + window - 1, len(months)):
        span = months[last - window + 1 : last + 1]
        trailing = _ratio(
            sum(month["official_movements"] for month in span),
            sum(month["baseline_movements"] for month in span),
        )
        if trailing is not None and trailing >= level:
            return str(months[last]["month"])
    return None


def _recovery_summary(icao: str, months: Sequence[Row], settings: Prereg) -> Row:
    """One airport: annual ratios, trough and first recovered month."""
    annual = [month for month in months if month["year"] == settings["annual_year"]]
    official = sum(month["official_movements"] for month in annual)
    mean_base = [
        None
        if month["movements_2018"] is None
        else (month["movements_2018"] + month["movements_2019"]) / 2
        for month in annual
    ]
    # Months with a ratio, in calendar order: every month after the baseline year.
    known = [month for month in months if month["ratio"] is not None]
    trough = min(
        range(len(known)),
        key=lambda index: (known[index]["ratio"], index),
        default=None,
    )
    return {
        "icao": icao,
        "ratio_2022": _ratio(
            official, sum(month["baseline_movements"] for month in annual)
        ),
        "ratio_2022_vs_2018": _ratio(
            official, _total([month["movements_2018"] for month in annual])
        ),
        "ratio_2022_vs_mean": _ratio(official, _total(mean_base)),
        "trough_month": None if trough is None else known[trough]["month"],
        "trough_ratio": None if trough is None else known[trough]["ratio"],
        "first_month_80": None
        if trough is None
        else _first_recovered_month(
            known,
            trough,
            int(settings["trailing_months"]),
            float(settings["recovered_ratio"]),
        ),
    }


def recovery(
    connection: duckdb.DuckDBPyConnection, prereg: Prereg
) -> dict[str, list[Row]]:
    """R: the monthly ratios and one summary row per airport."""
    months = [
        dict(zip(MONTH_COLUMNS, row, strict=True))
        for row in connection.execute(AIRPORT_MONTHS_SQL).fetchall()
    ]
    by_airport: dict[str, list[Row]] = {}
    for month in months:
        by_airport.setdefault(month["icao"], []).append(month)
    return {
        "monthly": [{key: month[key] for key in MONTHLY_KEYS} for month in months],
        "summary": [
            _recovery_summary(icao, by_airport[icao], prereg["r"])
            for icao in sorted(by_airport)
        ],
    }


# --- the airport-day table ----------------------------------------------------


def _text(column: Any) -> NDArray[np.str_]:
    return np.asarray(np.ma.filled(column, ""), dtype=np.str_)


def _floats(column: Any) -> NDArray[np.float64]:
    """A numeric column as floats, NULL as NaN."""
    return np.asarray(
        np.ma.filled(np.ma.masked_array(column).astype(np.float64), np.nan),
        dtype=np.float64,
    )


def load_days(connection: duckdb.DuckDBPyConnection) -> Days:
    """Read the airport-day table once, for V and G.

    A day with arrivals and no delay value has no reading (a blank delay cell
    counts as zero when arrivals exist, and the mart applies that rule), so it
    is refused here.
    """
    columns = connection.execute(AIRPORT_DAYS_SQL).fetchnumpy()
    days = Days(
        icao=_text(columns["icao"]),
        study=_text(columns["role"]) == "study",
        in_weather=np.asarray(
            np.ma.filled(columns["in_weather_analysis"], False), dtype=np.bool_
        ),
        year_month=_text(columns["year_month"]),
        week=np.asarray(columns["iso_year_week"], dtype=np.int64),
        day_class=_text(columns["day_class"]),
        band=_text(columns["load_band"]),
        arrivals=_floats(columns["arrivals"]),
        delay=_floats(columns["delay_total_min"]),
        weather_delay=_floats(columns["delay_weather_min"]),
    )
    with_arrivals = days.arrivals > 0
    if (
        np.isnan(days.arrivals).any()
        or np.isnan(days.delay[with_arrivals]).any()
        or np.isnan(days.weather_delay[with_arrivals]).any()
    ):
        raise ValueError(
            "mart_airport_day holds a day with arrivals and no delay value"
        )
    return days


def _adverse_day_classes(prereg: Prereg) -> list[str]:
    """Day-class labels of the adverse classes, worst first."""
    return [f"adverse_{name}" for name in prereg["weather"]["adverse_classes"]]


# --- V: event validation ------------------------------------------------------


def validation_classes(days: Days, prereg: Prereg) -> list[Row]:
    """V: one row per adverse day class, study airports, all months.

    ``lift`` = (weather-coded minutes on days of the class / all weather-coded
    minutes) / (arrivals on days of the class / all arrivals). The first ratio
    is ``share_weather_minutes_on_flagged_days``. Delay per arrival is
    all-cause minutes over arrivals; ``monotone`` is true when it rises
    strictly in the registered order (benign, marginal, the class).
    ``weather_days`` counts airport-days of the class, ``weather_weeks_*``
    distinct ISO weeks holding such a day in a month of that load band.
    """
    sample = days.study & days.in_weather
    counted = sample & (days.arrivals > 0)

    def arrivals_on(rows: NDArray[np.bool_]) -> float:
        return float(days.arrivals[rows & counted].sum())

    def weather_minutes_on(rows: NDArray[np.bool_]) -> float:
        return float(days.weather_delay[rows & counted].sum())

    def delay_per_arrival(rows: NDArray[np.bool_]) -> float | None:
        return _ratio(float(days.delay[rows & counted].sum()), arrivals_on(rows))

    per_arrival = {
        "benign": delay_per_arrival(days.day_class == "benign"),
        "marginal": delay_per_arrival(days.day_class == "marginal"),
    }
    order = list(prereg["eligibility"]["monotone_delay"])
    out: list[Row] = []
    for name, label in zip(
        prereg["weather"]["adverse_classes"], _adverse_day_classes(prereg), strict=True
    ):
        flagged = sample & (days.day_class == label)
        minutes_share = _ratio(weather_minutes_on(flagged), weather_minutes_on(sample))
        arrivals_share = _ratio(arrivals_on(flagged), arrivals_on(sample))
        per_arrival["adverse"] = delay_per_arrival(flagged)
        steps = [per_arrival[step] for step in order]
        known = [step for step in steps if step is not None]
        out.append(
            {
                "class": name,
                "lift": _ratio(minutes_share, arrivals_share),
                "delay_per_arrival_benign": per_arrival["benign"],
                "delay_per_arrival_marginal": per_arrival["marginal"],
                "delay_per_arrival_adverse": per_arrival["adverse"],
                "monotone": len(known) == len(steps)
                and all(
                    low < high for low, high in zip(known, known[1:], strict=False)
                ),
                "weather_days": int(flagged.sum()),
                "weather_weeks_high": int(
                    len(np.unique(days.week[flagged & (days.band == "high")]))
                ),
                "weather_weeks_low": int(
                    len(np.unique(days.week[flagged & (days.band == "low")]))
                ),
                "share_weather_minutes_on_flagged_days": minutes_share,
            }
        )
    return out


def weather_coverage(connection: duckdb.DuckDBPyConnection) -> list[Row]:
    """Share of hours per weather class, per airport and year."""
    rows = connection.execute(WEATHER_COVERAGE_SQL).fetchall()
    return [dict(zip(COVERAGE_COLUMNS, row, strict=True)) for row in rows]


# --- G: ground delay ----------------------------------------------------------


def _ground_row(
    days: Days,
    scope: str,
    band: str,
    in_scope: NDArray[np.bool_],
    adverse: NDArray[np.bool_],
    benign: NDArray[np.bool_],
    level: float,
    min_units: int,
) -> Row:
    """One scope and band: the estimate with its interval and its counts."""
    in_band = in_scope & (days.arrivals > 0)
    if band != "all":
        in_band &= days.band == band
    # The contrast: adverse against benign days of airport-years inside the
    # weather analysis. Marginal and unknown days are on neither side.
    sample = in_band & days.in_weather & (adverse | benign)
    outcome = days.delay[sample] / days.arrivals[sample]
    treated = adverse[sample]
    cell = np.char.add(np.char.add(days.icao[sample], "|"), days.year_month[sample])
    week = days.week[sample]

    # Unit = arrival: a day stands for its arrivals, each carrying the day's
    # delay per arrival.
    fit = estimator.within_cell(outcome, treated, cell, week, days.arrivals[sample])
    # The same reduction with one unit per day counts the days of the cells
    # that hold both an adverse and a benign day.
    day_counts = estimator.cell_weeks(outcome, treated, cell, week)
    interval = None if fit is None else inference.fit_interval(fit, level)
    published = (
        fit is not None
        and interval is not None
        and fit.n_treated >= min_units  # arrivals on adverse days
    )
    return {
        "scope": scope,
        "band": band,
        "estimate": interval.estimate if published and interval else None,
        "ci_lo": interval.lo if published and interval else None,
        "ci_hi": interval.hi if published and interval else None,
        "n_adverse_days": int(day_counts.n1.sum()),
        "n_benign_days": int(day_counts.n0.sum()),
        # The units behind the estimate: arrivals on those days.
        "n_adverse_arrivals": 0 if fit is None else int(round(fit.n_treated)),
        "n_benign_arrivals": 0 if fit is None else int(round(fit.n_control)),
        "weather_weeks": 0 if fit is None else fit.treated_weeks,
        # Every day with arrivals, whatever its weather class.
        "delay_per_arrival_all_days": _ratio(
            float(days.delay[in_band].sum()), float(days.arrivals[in_band].sum())
        ),
        "share_days_with_delay": _ratio(
            float((days.delay[in_band] > 0).sum()), float(in_band.sum())
        ),
    }


def ground(
    days: Days, prereg: Prereg, classes: Sequence[str] | None = None
) -> list[Row]:
    """G: all-cause delay per arrival, adverse against benign days.

    Rows: pooled over the study airports, then one airport at a time, each for
    all months and for the months of each load band. A day counts for its
    arrivals: the unit is the arrival, and every arrival carries the delay
    per arrival of its airport-day. The rows give the days and the arrivals
    of the cells that hold both an adverse and a benign day. An estimate with fewer
    than two weeks holding an adverse day, or with fewer adverse-day arrivals
    than the registered minimum, is left empty.

    ``classes`` narrows the adverse days to those classes; days of the others
    are then on neither side. Without it an adverse day is any of the four,
    which is G.
    """
    level = float(prereg["inference"]["level"])
    min_units = int(prereg["inference"]["min_flights_published"])
    labels = (
        _adverse_day_classes(prereg)
        if classes is None
        else [f"adverse_{name}" for name in classes]
    )
    adverse = np.isin(days.day_class, labels)
    benign = days.day_class == "benign"
    scopes: list[tuple[str, NDArray[np.bool_]]] = [(POOLED, days.study)]
    scopes += [(str(icao), days.icao == icao) for icao in np.unique(days.icao)]
    return [
        _ground_row(days, scope, band, in_scope, adverse, benign, level, min_units)
        for scope, in_scope in scopes
        for band in BANDS
    ]


# --- result files -------------------------------------------------------------


def build(connection: duckdb.DuckDBPyConnection, prereg: Prereg) -> dict[str, Payload]:
    """The content of the four result files, unrounded, keyed by file name."""
    days = load_days(connection)
    return {
        "selection.json": selection(connection),
        "recovery.json": recovery(connection, prereg),
        "validation.json": {
            "classes": validation_classes(days, prereg),
            "coverage": weather_coverage(connection),
        },
        "ground.json": ground(days, prereg),
    }


def _clean(value: Any) -> Any:
    """Fixed rounding for floats; a missing or undefined number becomes null."""
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, DECIMALS) + 0.0  # no negative zero
    return value


def _render_rows(rows: Sequence[Row]) -> str:
    if not rows:
        return "[]"
    lines = [
        json.dumps(
            {key: _clean(value) for key, value in row.items()},
            sort_keys=True,
            allow_nan=False,
        )
        for row in rows
    ]
    return "[\n" + ",\n".join(lines) + "\n]"


def render(payload: Payload) -> str:
    """The text of a result file: one row per line, sorted keys, 4 decimals."""
    if isinstance(payload, list):
        return _render_rows(payload) + "\n"
    sections = [
        f"{json.dumps(name)}: {_render_rows(rows)}"
        for name, rows in sorted(payload.items())
    ]
    return "{\n" + ",\n".join(sections) + "\n}\n"


def write(payloads: Mapping[str, Payload], directory: Path) -> None:
    """Write each result file into ``directory``, replacing it atomically."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads.items():
        temporary = directory / (name + ".tmp")
        temporary.write_text(render(payload), encoding="utf-8", newline="\n")
        os.replace(temporary, directory / name)


def output_dir(tier: str) -> Path:
    """Where ``run`` writes the four files of a tier.

    The official tier writes its result files directly. In the demo and full
    tiers the export stage is the writer of the result folder, so the files
    are left with the other analysis results under ``official/``.
    """
    paths = config.paths(tier)
    return paths.site_data if tier == "official" else paths.analysis / "official"


def _difference(ours: Any, theirs: Any, where: str) -> str | None:
    """The first place where two parsed files differ, or None."""
    is_number = [
        isinstance(side, int | float) and not isinstance(side, bool)
        for side in (ours, theirs)
    ]
    if all(is_number):
        if abs(ours - theirs) > CHECK_TOLERANCE:
            return f"{where}: {ours} against {theirs}"
        return None
    if type(ours) is not type(theirs):
        return f"{where}: {ours!r} against {theirs!r}"
    if isinstance(ours, dict):
        if ours.keys() != theirs.keys():
            return f"{where}: keys {sorted(ours)} against {sorted(theirs)}"
        pairs = [(ours[key], theirs[key], f"{where}.{key}") for key in sorted(ours)]
    elif isinstance(ours, list):
        if len(ours) != len(theirs):
            return f"{where}: {len(ours)} rows against {len(theirs)}"
        pairs = [
            (left, right, f"{where}[{index}]")
            for index, (left, right) in enumerate(zip(ours, theirs, strict=True))
        ]
    else:
        return None if ours == theirs else f"{where}: {ours!r} against {theirs!r}"
    for left, right, inner in pairs:
        found = _difference(left, right, inner)
        if found is not None:
            return found
    return None


def compare(directory: Path, committed: Path) -> int:
    """Compare the four files of ``directory`` with the committed ones.

    Numbers may differ by ``CHECK_TOLERANCE``; everything else must be equal.
    Returns 0 when all four agree, 1 when a file is missing or different.
    """
    failures = 0
    for name in FILES:
        theirs = committed / name
        if not theirs.exists():
            _say(f"check: {name} is missing from the committed result files")
            failures += 1
            continue
        found = _difference(
            json.loads((directory / name).read_text(encoding="utf-8")),
            json.loads(theirs.read_text(encoding="utf-8")),
            name,
        )
        if found is not None:
            _say(f"check: {found}")
            failures += 1
    if failures == 0:
        _say(f"check: {len(FILES)} files agree with the committed ones")
    return 1 if failures else 0


def run(tier: str, check: bool) -> int:
    """Run the official analyses on a built database and write the four files.

    With ``check`` the files are then compared with the committed result
    files (``site/data``).
    """
    paths = config.paths(tier)
    if not paths.database.exists():
        _say(f"no {tier} database: run `headwind build --tier {tier}` first")
        return 1
    connection = config.connect(tier, read_only=True)
    try:
        payloads = build(connection, load_prereg())
    finally:
        connection.close()
    directory = output_dir(tier)
    write(payloads, directory)
    _say(
        f"official analyses: {len(payloads)} files in "
        f"{directory.relative_to(config.root()).as_posix()}"
    )
    if check:
        return compare(directory, config.paths("full").site_data)
    return 0
