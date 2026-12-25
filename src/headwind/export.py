"""Result files of a tier: marts and analysis results in, JSON out.

    headwind export --tier demo

``run`` is the only writer of the result folder of the demo and full tiers
(``site/data`` for the full tier). It reads three things and computes no
estimate of its own:

- ``<analysis>/flights.json``, written by ``headwind analyse``
  (``analysis/flights.py`` and ``analysis/crossq.py``);
- the four official files that ``analysis/official.py`` leaves under
  ``<analysis>/official/``, copied byte for byte;
- a few rows of the built marts (airport labels, capture per month, the
  arrival funnel, row counts).

What the export adds is the publication rule and the wording. An estimate that
rests on fewer than ``inference.min_flights_published`` flights on either side
is written as null. The headline, the second line, the subhead and the
operations line are the registered sentences of ``analysis/prereg.toml``,
chosen by verdict and reason, with every placeholder filled from a value that
is in a result file. ``TRACE`` names that file, the key and the producer for
each placeholder. ``scope_line`` is the one sentence written here: it states
what the first figure of the headline covers, from the registered thresholds
and the classes that were pooled.

Every file is byte-stable for the same inputs: sorted keys, numbers rounded to
four decimals, no clock, no commit of the working tree.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import string
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import duckdb

from headwind import config
from headwind.analysis import crossq, flights, official
from headwind.checks import stale

Row = dict[str, Any]
Results = Mapping[str, Any]
Prereg = Mapping[str, Any]

META: Final = "meta.json"
CAPTURE: Final = "capture.json"
PENALTY: Final = "penalty.json"
SENSITIVITY: Final = "sensitivity.json"
HUBS: Final = "hubs.json"
QUESTION: Final = "original_question.json"
FUNNEL: Final = "funnel.json"
RECOVERY: Final = "recovery.json"
GROUND: Final = "ground.json"
# Written here. The four files of ``official.FILES`` are copied.
FLIGHT_FILES: Final = (META, CAPTURE, PENALTY, SENSITIVITY, HUBS, QUESTION, FUNNEL)

MINUS: Final = "\u2212"
UNKNOWN: Final = "n/a"
L_BANDS: Final = ("high", "mid", "low", "difference")

# Placeholder of a registered sentence -> (result file, key, producer). The key
# is dotted: the rows it selects, then the column. ``tests/guards/
# test_traceability.py`` asserts that every placeholder of ``[headlines]`` is
# listed and that the column exists in the file.
TRACE: Final[dict[str, tuple[str, str, str]]] = {
    "p_high": (
        PENALTY,
        "pooled.high.arrival.estimate",
        "flights.analyse, P: pooled gap of the eligible classes in high-load "
        "months at the study airports (mart_flights_at_hub)",
    ),
    "p_lo": (
        PENALTY,
        "pooled.high.arrival.ci_lo",
        "flights.block: the wider of the t interval clustered by ISO week and "
        "the week bootstrap",
    ),
    "p_hi": (PENALTY, "pooled.high.arrival.ci_hi", "flights.block, as p_lo"),
    "l_high": (
        PENALTY,
        "l_standardised.high.arrival.estimate",
        "flights.l_combined: class-weighted gap in high-load months on routes "
        "with a contributing cell in both bands",
    ),
    "l_low": (
        PENALTY,
        "l_standardised.low.arrival.estimate",
        "flights.l_combined: the same routes and weights in low-load months",
    ),
    "d": (
        PENALTY,
        "l_standardised.difference.arrival.estimate",
        "flights.l_combined, L: sum over classes of weight x (high minus low)",
    ),
    "d_lo": (
        PENALTY,
        "l_standardised.difference.arrival.ci_lo",
        "flights.block: per-week scores of all terms combined, the wider of "
        "the t interval and the week bootstrap",
    ),
    "d_hi": (
        PENALTY,
        "l_standardised.difference.arrival.ci_hi",
        "flights.block, as d_lo",
    ),
    "pl": (
        PENALTY,
        "pooled.high.placebo.estimate",
        "flights.analyse, placebo: control arrivals, weather of the same hours "
        "7 days later (mart_flights_at_hub.exposure_plus7d)",
    ),
    "pl_lo": (PENALTY, "pooled.high.placebo.ci_lo", "flights.block, t interval"),
    "pl_hi": (PENALTY, "pooled.high.placebo.ci_hi", "flights.block, t interval"),
    "n_hold": (
        SENSITIVITY,
        "decision.P.holds",
        "flights.analyse: decision alternatives of P whose interval lies above "
        "0, counted over the rows with role decision other than primary",
    ),
    "g": (
        GROUND,
        "pooled.high.estimate",
        "official.ground, G: all-cause ATFM arrival delay per arrival, adverse "
        "against benign days in high-load months (mart_airport_day)",
    ),
    "g_lo": (GROUND, "pooled.high.ci_lo", "official.ground, t interval"),
    "g_hi": (GROUND, "pooled.high.ci_hi", "official.ground, t interval"),
    "n_study": (
        META,
        "counts.n_study",
        "dim_airport: airports with role study (int_airports_ranked)",
    ),
    "r_lo": (
        RECOVERY,
        "summary.ratio_2022",
        "official.recovery, R: smallest annual ratio among the study airports "
        "(mart_airport_month), as a percentage",
    ),
    "r_hi": (
        RECOVERY,
        "summary.ratio_2022",
        "official.recovery, R: largest annual ratio among the study airports, "
        "as a percentage",
    ),
    "k_raw": (
        HUBS,
        "airports.ratio_opensky_raw_2022",
        "flights.capture, C: study airports whose raw 2022 count is above "
        "their 2019 count (mart_capture_month)",
    ),
    "n_arrivals": (
        META,
        "counts.arrivals_compared",
        "export.arrivals_compared: treated plus control arrivals of the pooled "
        "rows of penalty.json, summed over the three load bands (cells that "
        "hold both sides)",
    ),
    "min_effect": (META, "operations_line", "analysis/prereg.toml [operations]"),
    "ac_hours": (META, "operations_line", "analysis/prereg.toml [operations]"),
    "arr_ref": (META, "operations_line", "analysis/prereg.toml [operations]"),
}

# How the scope line names a weather class: as a condition, and as a noun.
# ``{visibility}`` is the registered threshold of the primary scheme.
CLASS_CONDITIONS: Final = {
    "thunderstorm": "a thunderstorm at the airport",
    "snow_ice": "moderate or heavy snow or freezing precipitation",
    "low_visibility": "visibility under {visibility:,} m",
    "strong_wind": "strong wind",
}
CLASS_NOUNS: Final = {
    "thunderstorm": "thunderstorms",
    "snow_ice": "snow or ice",
    "low_visibility": "low visibility",
    "strong_wind": "strong wind",
}

# Why an estimate is null, in words.
REASONS: Final = {
    "no_contributing_cell": (
        "no route, month and time of day holds both bad and clear weather"
    ),
    "under_two_treated_weeks": "fewer than 2 weeks with an arrival in bad weather",
    "l_not_assessable": "fewer than 2 kinds of weather can be compared",
    "under_min_flights": "fewer than {n} flights on one side",
}

# === mart reads: begin ======================================================
# Every statement of this module that reads the built database.

AIRPORTS_SQL: Final = """
select
    a.icao,
    a.iata,
    a.city_label as city,
    a.role,
    coalesce(bool_and(c.in_weather_analysis), false) as in_weather_analysis
from main.dim_airport as a
left join main.mart_weather_coverage as c on a.icao = c.icao
group by a.icao, a.iata, a.city_label, a.role
order by a.role = 'study' desc, a.icao
"""

CAPTURE_SQL: Final = """
select
    icao,
    year_month as month,
    opensky_movements,
    capture_ratio,
    ratio_opensky_raw
from main.mart_capture_month
order by icao, year_month
"""

FUNNEL_SQL: Final = """
select
    f.icao,
    f.year,
    f.exposure_group as "group",
    f.step_name as step,
    f.n_flights as n,
    f.n_flights / nullif(
        first_value(f.n_flights) over (
            partition by f.icao, f.year, f.exposure_group
            order by f.step
        ),
        0
    ) as share_of_first
from main.audit_arrival_funnel as f
order by f.icao, f.year, f.exposure_group, f.step
"""

FLIGHT_ROWS_SQL: Final = """
select
    (select sum(file_rows) from main.int_flights_monthly_profile) as source_rows,
    (select count(*) from main.int_flights_scoped) as scoped_flights
"""

# === mart reads: end ========================================================


def _say(message: str) -> None:
    print(f"headwind: {message}", file=sys.stderr, flush=True)


def _number(value: Any) -> float | None:
    """A float at the precision of the result files; undefined becomes None."""
    if value is None:
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return round(number, official.DECIMALS) + 0.0  # no negative zero


def _count(value: Any) -> int:
    return 0 if value is None else int(round(float(value)))


def _rows(connection: duckdb.DuckDBPyConnection, sql: str) -> list[Row]:
    cursor = connection.execute(sql)
    names = [column[0] for column in cursor.description]
    return [
        {
            name: _number(value) if isinstance(value, float) else value
            for name, value in zip(names, record, strict=True)
        }
        for record in cursor.fetchall()
    ]


# --- the publication rule ---------------------------------------------------


def null_reason(block: Mapping[str, Any], min_flights: int) -> str | None:
    """Why the estimate of an analysis block is not published, or None.

    A block is published when it could be estimated and both sides hold at
    least ``min_flights`` flights: the rule of ``flights.enough_flights``,
    which the analysis applies as ``publishable``. A weighted sum over weather
    classes carries a stricter flag (every class holds the minimum), and a
    false flag is honoured here.
    """
    if not block["estimable"]:
        return str(block["reason"] or "no_contributing_cell")
    enough = flights.enough_flights(block["n_treated"], block["n_control"], min_flights)
    if not enough or block.get("publishable") is False:
        return "under_min_flights"
    return None


def reading(block: Mapping[str, Any], min_flights: int) -> Row:
    """The published columns of one analysis block, rounded."""
    shown = null_reason(block, min_flights) is None
    return {
        "estimate": _number(block["estimate"]) if shown else None,
        "ci_lo": _number(block["ci_lo"]) if shown else None,
        "ci_hi": _number(block["ci_hi"]) if shown else None,
        "ci_method": block["ci_method"] if shown else None,
        "n_treated": _count(block["n_treated"]),
        "n_control": _count(block["n_control"]),
        "n_cells": _count(block["n_cells"]),
        "treated_weeks": _count(block["treated_weeks"]),
    }


def _reason_text(code: str | None, min_flights: int) -> str | None:
    return None if code is None else REASONS.get(code, code).format(n=min_flights)


# --- result files -----------------------------------------------------------


def penalty(results: Results, prereg: Prereg) -> list[Row]:
    """Gaps by scope, load band and role.

    Scopes: ``pooled``, each adverse class, each airport (ICAO code),
    ``l_standardised`` and ``l_class:<class>``. The pooled arrival row of the
    band of P is P itself, with the interval that decides. The placebo is the
    pooled row with role ``placebo``: the registered one in the band of P,
    and the same contrast in the other bands and as high minus low (band
    ``difference``), which enter no rule. ``placebo_benign_only`` is the same
    contrast with only later-benign flights as control, ``placebo_before_shock``
    and ``placebo_after_shock`` are the registered placebo on each side of the
    shock, and the placebo of scope ``l_standardised`` is built as L is.
    ``registered`` is false on every row added after the first full run (``docs/deviations.md``).
    """
    minimum = int(prereg["inference"]["min_flights_published"])
    p_band = str(prereg["p"]["band"])
    classes = results["eligibility"]

    def row(
        scope: str,
        band: str,
        role: str,
        block: Mapping[str, Any],
        weight: float | None = None,
        registered: bool = True,
    ) -> Row:
        flags = classes.get(scope)
        return {
            "scope": scope,
            "band": band,
            "role": role,
            "registered": registered,
            **reading(block, minimum),
            "weight": _number(weight),
            "eligible": bool(flags["eligible"]) if flags else None,
            "eligibility": dict(flags["passes"]) if flags else None,
        }

    rows = []
    for gap in results["gaps"]:
        key = (gap["scope"], gap["band"], gap["role"])
        block = results["p"] if key == ("pooled", p_band, "arrival") else gap
        rows.append(row(*key, block))
    rows.append(row("pooled", p_band, "placebo", results["placebo"]))
    for band, found in results["placebo_bands"].items():
        rows.append(row("pooled", band, "placebo", found, registered=False))
    for band, found in results["placebo_benign_only"].items():
        rows.append(row("pooled", band, "placebo_benign_only", found, registered=False))
    for role, found in results["placebo_periods"].items():
        rows.append(row("pooled", "high", role, found, registered=False))
    for band in L_BANDS:
        if band in results["placebo_l"]:
            found = results["placebo_l"][band]
            rows.append(row("l_standardised", band, "placebo", found, registered=False))
    for airport in results["airports"]:
        rows.append(row(airport["icao"], "high", "arrival", airport["penalty"]))
    standardised = results["l"]
    if standardised["assessable"]:
        for band in L_BANDS:
            rows.append(row("l_standardised", band, "arrival", standardised[band]))
    for by_class in standardised["class_rows"]:
        for band in L_BANDS:
            rows.append(
                row(
                    f"l_class:{by_class['class']}",
                    band,
                    "arrival",
                    by_class[band],
                    by_class["weight"],
                )
            )
    return rows


def sensitivity(results: Results, prereg: Prereg) -> list[Row]:
    """Every registered variant of P and of L, P first.

    The leave-one-out row is a range: ``ci_lo`` and ``ci_hi`` hold the smallest
    and the largest estimate over the runs that leave one study airport out,
    ``estimate`` is the estimate of the primary specification that the range
    surrounds, and the two counts are the smallest among the runs.
    ``registered`` is false on a version added after the first full run
    (``docs/deviations.md``). On the versions with wider clusters
    ``treated_weeks`` counts treated clusters. On the versions net of the placebo
    ``n_treated`` adds the arrivals treated in both contrasts.
    """
    minimum = int(prereg["inference"]["min_flights_published"])
    primary = {
        row["test"]: row
        for row in results["variants"]
        if row["variant"] == prereg["primary"]["id"]
    }
    rows = []
    for variant in results["variants"]:
        head = {key: variant[key] for key in ("variant", "label", "role", "test")}
        head["registered"] = bool(variant.get("registered", True))
        if "by_airport" in variant:
            runs = variant["by_airport"]
            shown = bool(variant["estimable"]) and all(
                run["publishable"] for run in runs
            )
            centre = reading(primary[variant["test"]], minimum)["estimate"]
            body = {
                "estimate": centre if shown else None,
                "ci_lo": _number(variant["range_lo"]) if shown else None,
                "ci_hi": _number(variant["range_hi"]) if shown else None,
                "n_treated": min((_count(run["n_treated"]) for run in runs), default=0),
                "treated_weeks": min(
                    (_count(run["treated_weeks"]) for run in runs), default=0
                ),
            }
        else:
            found = reading(variant, minimum)
            body = {
                key: found[key]
                for key in ("estimate", "ci_lo", "ci_hi", "n_treated", "treated_weeks")
            }
        rows.append(
            {
                **head,
                **body,
                "estimable": bool(variant["estimable"]),
                "holds": bool(variant["holds"]),
            }
        )
    return sorted(rows, key=lambda row: ("P", "L").index(row["test"]))


def hubs(results: Results, airports: Sequence[Row], prereg: Prereg) -> dict[str, Any]:
    """One row per study or reserve airport, study airports first.

    ``penalty_*`` is the pooled gap of the airport in high-load months (H),
    ``air_day_*`` the same gap on the airport-day exposure (the ledger), with
    days of all four adverse classes. ``air_day_pooled_*`` and
    ``ground_day_pooled_*`` are the gap in the air and the ground delay per
    arrival on days of the pooled classes alone; the block ``pooled_days`` names
    those classes and its ``registered`` (false) speaks for both.
    ``reliability`` is the share of the spread between the study airports that
    is signal. ``penalty_standardised_*`` is the same gap with every airport
    on one mix of weather classes (the weights of L), and ``standardised``
    says how the ranking fares under it: the airports with both gaps, the
    reliability of the standardised one and the rank correlation between the
    two. Its ``registered`` is false and speaks for the
    ``penalty_standardised_*`` columns too.
    """
    minimum = int(prereg["inference"]["min_flights_published"])
    analysed = {row["icao"]: row for row in results["airports"]}
    captured = {row["icao"]: row for row in results["capture"]["airports"]}
    rows = []
    for airport in airports:
        found = analysed[airport["icao"]]
        gap, day = found["penalty"], found["air_day"]
        shown, shown_day = reading(gap, minimum), reading(day, minimum)
        shown_mix = reading(found["penalty_standardised"], minimum)
        shown_pooled = reading(found["air_day_pooled"], minimum)
        # The publication rule is already applied where the ground rows are made.
        ground: Mapping[str, Any] = found["ground_day_pooled"] or {}
        reasons = {
            name: _reason_text(null_reason(block, minimum), minimum)
            for name, block in (("penalty", gap), ("air_day", day))
        }
        texts = sorted({text for text in reasons.values() if text is not None})
        if len(texts) > 1:
            texts = [f"{name}: {text}" for name, text in reasons.items() if text]
        capture = {
            key: _number(value)
            for key, value in captured.get(airport["icao"], {}).items()
            if key != "icao"
        }
        rows.append(
            {
                **airport,
                "n_arrivals": _count(found["n_arrivals"]),
                "penalty_estimate": shown["estimate"],
                "penalty_ci_lo": shown["ci_lo"],
                "penalty_ci_hi": shown["ci_hi"],
                "penalty_shrunk": _number(found["penalty_shrunk"])
                if shown["estimate"] is not None
                else None,
                "penalty_standardised_estimate": shown_mix["estimate"],
                "penalty_standardised_ci_lo": shown_mix["ci_lo"],
                "penalty_standardised_ci_hi": shown_mix["ci_hi"],
                "air_day_estimate": shown_day["estimate"],
                "air_day_ci_lo": shown_day["ci_lo"],
                "air_day_ci_hi": shown_day["ci_hi"],
                "air_day_pooled_estimate": shown_pooled["estimate"],
                "air_day_pooled_ci_lo": shown_pooled["ci_lo"],
                "air_day_pooled_ci_hi": shown_pooled["ci_hi"],
                "ground_day_pooled_estimate": _number(ground.get("estimate")),
                "ground_day_pooled_ci_lo": _number(ground.get("ci_lo")),
                "ground_day_pooled_ci_hi": _number(ground.get("ci_hi")),
                "n_pooled_days": _count(ground.get("n_adverse_days")),
                **capture,
                "reason": "; ".join(texts) or None,
            }
        )
    mix = results["h"]["standardised"]
    return {
        "airports": rows,
        "reliability": _number(results["h"]["reliability"]),
        "standardised": {
            "registered": False,
            "weights": {name: _number(share) for name, share in mix["weights"].items()},
            "n_airports": _count(mix["n_airports"]),
            "reliability": _number(mix["reliability"]),
            "rank_correlation": _number(mix["rank_correlation"]),
        },
        "pooled_days": {
            "registered": False,
            "classes": list(results["eligible_classes"]),
        },
    }


def original_question(results: Results) -> dict[str, list[Row]]:
    """Q: one point per airport and one row of statistics per variant.

    ``registered`` is false on the class-standardised row, added after the
    first full run (``docs/deviations.md``).
    """
    source = results["crossq"]
    points = [
        {
            "icao": point["icao"],
            "x": _number(point["x"]),
            "x_se": _number(point["x_se"]),
            "x_shrunk": _number(point["x_shrunk"]),
            "x_standardised": _number(point["x_standardised"]),
            "n_treated": _count(point["n_treated"]),
            "y": _number(point["y"]),
        }
        for point in sorted(
            source["points"], key=lambda row: (row["role"] != "study", row["icao"])
        )
    ]
    stats = [
        {
            key: _number(value) if isinstance(value, float) else value
            for key, value in row.items()
            if key not in ("airports", "decides")
        }
        | {"registered": row["variant"] != crossq.STANDARDISED}
        for row in source["stats"]
    ]
    return {"points": points, "stats": stats}


# --- the registered sentences -----------------------------------------------


def minutes(value: float | None) -> str:
    """Minutes with one decimal, a true minus sign and no negative zero."""
    if value is None:
        return UNKNOWN
    text = f"{abs(value):.1f}"
    return f"{MINUS}{text}" if value < 0 and float(text) != 0 else text


def percent(value: float | None) -> str:
    return UNKNOWN if value is None else f"{value * 100:.0f}"


def _listed(items: Sequence[str], last: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {last} {items[-1]}"


def scope_line(results: Results, prereg: Prereg) -> str:
    """What the first figure of the headline covers, in one or two sentences.

    The registered headline says "bad weather" and "a busy European hub". This
    line names the months (the band of P and its threshold), the kinds of
    weather that were pooled and the kinds that were not. It holds thresholds
    and class names only, never an estimate.
    """
    band = str(prereg["p"]["band"])
    load, year = prereg["load"], int(prereg["baseline"]["year"])
    months = {
        "high": f"at least {load['high']:.0%}",
        "low": f"under {load['low']:.0%}",
        "mid": f"between {load['low']:.0%} and {load['high']:.0%}",
    }[band]
    visibility = int(prereg["weather"]["primary"]["low_visibility_below_m"])
    pooled = list(results["eligible_classes"])
    apart = [
        name for name in prereg["weather"]["adverse_classes"] if name not in pooled
    ]
    first = (
        f"The first figure covers months in which the airport handled {months} of "
        f"the traffic of the same month of {year}."
    )
    if not pooled:
        return first
    conditions = [
        CLASS_CONDITIONS[name].format(visibility=visibility) for name in pooled
    ]
    second = f"Bad weather means {_listed(conditions, 'or')}."
    if apart:
        nouns = [CLASS_NOUNS[name] for name in apart]
        verb = "is" if len(nouns) == 1 else "are"
        second = (
            f"{second[:-1]}; {_listed(nouns, 'and')} {verb} reported apart, and "
            "rain and other marginal hours are on neither side."
        )
    return f"{first} {second}"


def arrivals_compared(penalty_rows: Sequence[Row]) -> int:
    """Arrivals that enter the pooled comparison in any load band.

    Treated plus control arrivals of the pooled arrival rows, which count the
    cells that hold both sides. A cell lies in one airport-month and so in one
    band: the three bands add up without counting an arrival twice.
    """
    return sum(
        row["n_treated"] + row["n_control"]
        for row in penalty_rows
        if (row["scope"], row["role"]) == ("pooled", "arrival")
        and row["band"] in flights.BANDS
    )


def headline_template(prereg: Prereg, verdict: Mapping[str, Any]) -> str:
    """The registered headline for a verdict of P, of L and a reason."""
    lines = prereg["headlines"]
    if verdict["p"] == "yes":
        return str(lines["p_yes"][f"l_{verdict['l']}"])
    if verdict["p"] == "negligible":
        return str(lines["p_negligible"])
    if verdict["p"] == "inconclusive":
        return str(lines["p_inconclusive"][verdict["p_reason"]])
    raise ValueError(f"no headline is registered for P = {verdict['p']!r}")


def fill(template: str, values: Mapping[str, str]) -> str:
    """A registered sentence with its placeholders filled.

    A placeholder outside ``TRACE`` raises: no number reaches a sentence
    without a file and a key behind it.
    """
    names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
    untraced = sorted(names - set(TRACE))
    if untraced:
        raise ValueError(f"placeholders outside TRACE: {untraced}")
    return template.format(**values)


def placeholder_values(
    penalty_rows: Sequence[Row],
    sensitivity_rows: Sequence[Row],
    hub_rows: Sequence[Row],
    ground_rows: Sequence[Row],
    recovery_summary: Sequence[Row],
    counts: Mapping[str, int],
    prereg: Prereg,
) -> dict[str, str]:
    """Every placeholder of ``TRACE`` as text, read from the result files."""
    band = str(prereg["p"]["band"])
    year = int(prereg["r"]["annual_year"])
    gaps = {(row["scope"], row["band"], row["role"]): row for row in penalty_rows}
    ground = {(row["scope"], row["band"]): row for row in ground_rows}
    empty: Row = {}

    def gap(scope: str, where: str, role: str, column: str) -> str:
        return minutes(gaps.get((scope, where, role), empty).get(column))

    study = {row["icao"] for row in hub_rows if row["role"] == "study"}
    levels = [
        row[f"ratio_{year}"]
        for row in recovery_summary
        if row["icao"] in study and row[f"ratio_{year}"] is not None
    ]
    raw = [row.get(f"ratio_opensky_raw_{year}") for row in hub_rows]
    holding = sum(
        bool(row["holds"])
        for row in sensitivity_rows
        if row["test"] == "P"
        and row["role"] == "decision"
        and row["variant"] != prereg["primary"]["id"]
    )
    pooled_ground = ground.get(("pooled", band), empty)
    operations = prereg["operations"]
    return {
        "p_high": gap("pooled", band, "arrival", "estimate"),
        "p_lo": gap("pooled", band, "arrival", "ci_lo"),
        "p_hi": gap("pooled", band, "arrival", "ci_hi"),
        "l_high": gap("l_standardised", "high", "arrival", "estimate"),
        "l_low": gap("l_standardised", "low", "arrival", "estimate"),
        "d": gap("l_standardised", "difference", "arrival", "estimate"),
        "d_lo": gap("l_standardised", "difference", "arrival", "ci_lo"),
        "d_hi": gap("l_standardised", "difference", "arrival", "ci_hi"),
        "pl": gap("pooled", band, "placebo", "estimate"),
        "pl_lo": gap("pooled", band, "placebo", "ci_lo"),
        "pl_hi": gap("pooled", band, "placebo", "ci_hi"),
        "n_hold": str(holding),
        "g": minutes(pooled_ground.get("estimate")),
        "g_lo": minutes(pooled_ground.get("ci_lo")),
        "g_hi": minutes(pooled_ground.get("ci_hi")),
        "n_study": f"{counts['n_study']:,}",
        "r_lo": percent(min(levels, default=None)),
        "r_hi": percent(max(levels, default=None)),
        "k_raw": str(
            sum(
                1
                for row, value in zip(hub_rows, raw, strict=True)
                if row["role"] == "study" and value is not None and value > 1.0
            )
        ),
        # The same function fills meta.json counts.arrivals_compared.
        "n_arrivals": f"{arrivals_compared(penalty_rows):,}",
        "min_effect": f"{operations['min_effect']:g}",
        "ac_hours": f"{operations['ac_hours']:g}",
        "arr_ref": f"{operations['arr_ref']:,}",
    }


# --- the whole export -------------------------------------------------------


def _sha256(path: Path) -> str:
    """sha256 of a text file with LF line endings, so Windows and CI agree."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def build(
    connection: duckdb.DuckDBPyConnection,
    results: Results,
    official_files: Mapping[str, Any],
    prereg: Prereg,
    identity: Mapping[str, str],
) -> dict[str, Any]:
    """The content of the files this module writes, keyed by file name.

    ``results`` is the parsed ``flights.json``, ``official_files`` the parsed
    official files by name, ``identity`` the fields of ``meta.json`` that
    name the tier, the code, the data and the plan.
    """
    penalty_rows = penalty(results, prereg)
    sensitivity_rows = sensitivity(results, prereg)
    hub_file = hubs(results, _rows(connection, AIRPORTS_SQL), prereg)
    flight_rows = _rows(connection, FLIGHT_ROWS_SQL)[0]
    counts = {
        "n_study": len(results["specification"]["study_airports"]),
        "n_reserve": len(results["specification"]["reserve_airports"]),
        "source_rows": _count(flight_rows["source_rows"]),
        "scoped_flights": _count(flight_rows["scoped_flights"]),
        "arrivals_analysed": _count(results["counts"]["arrivals"]),
        "arrivals_compared": arrivals_compared(penalty_rows),
        "cells": _count(results["p"]["n_cells"]),
        "treated_weeks": _count(results["p"]["treated_weeks"]),
    }
    verdict = {
        key: results["verdicts"][key]
        for key in ("p", "p_reason", "l", "q", "q_direction")
    }
    clustering = results["clustering"]
    values = placeholder_values(
        penalty_rows,
        sensitivity_rows,
        hub_file["airports"],
        official_files[GROUND],
        official_files[RECOVERY]["summary"],
        counts,
        prereg,
    )
    lines = prereg["headlines"]
    meta = {
        **identity,
        "verdicts": verdict,
        "headline": fill(headline_template(prereg, verdict), values),
        "second_line": fill(lines["second_line"], values),
        "subhead": fill(lines["subhead"], values),
        "operations_line": fill(lines["operations_line"], values),
        "scope_line": scope_line(results, prereg),
        "counts": counts,
        # What the primary design does with every arrival of ``arrivals_analysed``,
        # by load band: on a side, or left out and counted.
        "sample_by_band": {
            band: {name: _count(n) for name, n in sorted(categories.items())}
            for band, categories in results["counts"]["by_band"].items()
        },
        "bootstrap_draws": _count(results["specification"]["bootstrap_draws"]),
        "clustering": {
            "registered": False,
            "cluster": clustering["cluster"],
            "weeks": _count(clustering["weeks"]),
            "week_lag1_r": _number(clustering["week_lag1_r"]),
            "week_lag1_pairs": _count(clustering["week_lag1_pairs"]),
            # The same check on the scores of D.
            "difference_week_lag1_r": _number(clustering["difference_week_lag1_r"]),
            "difference_week_lag1_pairs": _count(
                clustering["difference_week_lag1_pairs"]
            ),
        },
    }
    return {
        META: meta,
        CAPTURE: _rows(connection, CAPTURE_SQL),
        PENALTY: penalty_rows,
        SENSITIVITY: sensitivity_rows,
        HUBS: hub_file,
        QUESTION: original_question(results),
        FUNNEL: _rows(connection, FUNNEL_SQL),
    }


def render(name: str, payload: Any) -> str:
    """The text of a result file.

    Files made of rows take the layout of the official files (one row per
    line). ``meta.json`` and ``hubs.json`` hold values beside their rows and
    are written as indented JSON.
    """
    if name in (META, HUBS):
        return json.dumps(payload, indent=1, sort_keys=True, allow_nan=False) + "\n"
    return official.render(payload)


def _replace(path: Path, content: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def run(tier: str) -> int:
    """CLI entry of ``headwind export``."""
    if tier == "official":
        _say("export: the official tier has no flights; `headwind official` writes it")
        return 0
    paths = config.paths(tier)
    root = config.root()
    source = official.output_dir(tier)
    needed = [paths.analysis / flights.RESULT_FILE]
    needed += [source / name for name in official.FILES]
    missing = [path for path in [paths.database, *needed] if not path.exists()]
    if missing:
        listed = ", ".join(path.relative_to(root).as_posix() for path in missing)
        _say(f"export: missing {listed}: run build and analyse on the {tier} tier")
        return 1
    prereg = official.load_prereg()
    results = json.loads(needed[0].read_text(encoding="utf-8"))
    official_files = {
        name: json.loads((source / name).read_text(encoding="utf-8"))
        for name in official.FILES
    }
    identity = {
        "data_kind": tier,
        "code_hash": stale.code_hash(),
        "lock_sha256": _sha256(paths.sources_lock),
        # The tag of the frozen plan: it names one commit and needs no git call.
        "plan_commit": str(prereg["tag"]),
        "prereg_sha256": _sha256(root / "analysis" / "prereg.toml"),
    }
    connection = config.connect(tier, read_only=True)
    try:
        payloads = build(connection, results, official_files, prereg, identity)
    finally:
        connection.close()
    paths.site_data.mkdir(parents=True, exist_ok=True)
    for name in official.FILES:
        _replace(paths.site_data / name, (source / name).read_bytes())
    for name in FLIGHT_FILES:
        text = render(name, payloads[name])
        _replace(paths.site_data / name, text.encode("utf-8"))
    _say(
        f"export: {len(official.FILES) + len(FLIGHT_FILES)} files in "
        f"{paths.site_data.relative_to(root).as_posix()}"
    )
    _say(f"export: {payloads[META]['headline']}")
    return 0
