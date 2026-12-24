"""Everything the page derives from the result files, as one template context.

The templates get the result files under their own names (``meta``, ``recovery``
and so on), the registered thresholds as ``plan`` and the values built here as
``view``. ``SOURCES`` names the files behind every key of ``view``, so a number
on the page leads back to an export without reading this module.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from statistics import NormalDist
from typing import Any, Final

from markupsafe import Markup

from headwind.site import charts
from headwind.site.charts import count, interval, known, minutes, percent
from headwind.site.svg import MINUS

Row = dict[str, Any]
Data = dict[str, Any]

CLASS_LABELS: Final = {
    "thunderstorm": "Thunderstorm",
    "snow_ice": "Snow and ice",
    "low_visibility": "Low visibility",
    "strong_wind": "Strong wind",
}
# The same kinds inside a sentence, after "arrivals in".
CLASS_PROSE: Final = {
    "thunderstorm": "thunderstorms",
    "snow_ice": "snow or ice",
    "low_visibility": "low visibility",
    "strong_wind": "strong wind",
}
STEP_LABELS: Final = {
    "scoped_arrivals": "Arrivals at the airport",
    "not_self_loop": "Origin differs from destination",
    "origin_resolved": "Origin known",
    "complete_track": "Track starts and ends near the ground",
    "duration_in_bounds": "Duration plausible for the route",
    "weather_known": "Weather report in the hour",
}
BAND_LABELS: Final = {
    "high": "busy",
    "mid": "in between",
    "low": "quiet",
    "difference": "busy minus quiet",
}
VERDICT_LABELS: Final = {
    "yes": "yes",
    "no": "no",
    "negligible": "negligible",
    "inconclusive": "inconclusive",
    "not_assessable": "not assessable",
    "not_read": "not read, because the first test did not pass",
}

# Key of ``view`` -> result files (without .json) it is computed from. ``plan``
# is analysis/prereg.toml. The receipts are ``run`` and ``mutations``.
SOURCES: Final[dict[str, tuple[str, ...]]] = {
    "level": ("plan",),
    "years": ("plan",),
    "load": ("plan",),
    "n_alternatives": ("plan",),
    "power_airports": ("plan",),
    "headline_lead": ("meta",),
    "headline_rest": ("meta",),
    "hero": ("penalty",),
    "chart1": ("penalty",),
    "gap": ("penalty",),
    "shift": ("penalty",),
    "chart2": ("hubs", "ground", "sensitivity", "recovery"),
    "ground": ("ground",),
    "air_day": ("sensitivity",),
    "spread": ("hubs", "plan"),
    "chart3": ("recovery", "capture"),
    "recovery": ("recovery", "hubs"),
    "chart4": ("original_question", "hubs"),
    "question": ("original_question",),
    "chart5": ("sensitivity", "penalty"),
    "picker": ("recovery", "hubs", "ground", "sensitivity"),
    "eligibility": ("penalty", "validation"),
    "selection": ("selection",),
    "coverage": ("validation", "hubs"),
    "funnel": ("funnel",),
    "receipt": ("run", "mutations", "meta"),
    "verdicts": ("meta",),
    "limits": ("plan",),
}


def table(head: list[str], rows: list[list[str]], caption: str) -> Data:
    return {"head": head, "rows": rows, "caption": caption}


def month_name(month: str | None) -> str:
    """``2020-04`` as ``Apr 2020``. None as ``not reached``."""
    if month is None:
        return "not reached"
    names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return f"{names[int(month[5:]) - 1]} {month[:4]}"


def split_headline(headline: str) -> tuple[str, str]:
    """First sentence and the rest, so the first can be set larger."""
    parts = re.split(r"(?<=\.)\s+(?=[A-Z])", headline, maxsplit=1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def join_words(words: list[str]) -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def airports_needed(r: float, power: float, level: float) -> int:
    """Sample size at which a correlation ``r`` is found (Fisher approximation)."""
    z = NormalDist().inv_cdf
    total = z(0.5 + level / 2) + z(power)
    return math.ceil((total / math.atanh(r)) ** 2 + 3)


class Results:
    """The result files with the lookups the page needs."""

    def __init__(self, data: Data, plan: Data) -> None:
        self.data = data
        self.plan = plan
        self.hubs: list[Row] = data["hubs"]["airports"]
        self.study = [hub for hub in self.hubs if hub["role"] == "study"]
        self.summary = {row["icao"]: row for row in data["recovery"]["summary"]}
        self.by_scope = {
            (row["scope"], row["band"], row["role"]): row for row in data["penalty"]
        }
        self.ground = {(row["scope"], row["band"]): row for row in data["ground"]}
        self.level = round(plan["inference"]["level"] * 100)

    def gap(self, scope: str, band: str, role: str = "arrival") -> Row | None:
        return self.by_scope.get((scope, band, role))

    def variant(self, name: str, test: str) -> Row | None:
        for row in self.data["sensitivity"]:
            if row["variant"] == name and row["test"] == test:
                found: Row = row
                return found
        return None

    def eligible(self, scope: str) -> bool:
        row = self.gap(scope, "high")
        return bool(row and row["eligible"])

    def classes(self) -> list[str]:
        """Pooled classes first, larger busy-month gaps first."""

        def order(scope: str) -> tuple[bool, float]:
            row = self.gap(scope, "high")
            size = float(row["estimate"]) if row is not None and known(row) else -99.0
            return (not self.eligible(scope), -size)

        present = [k for k in CLASS_LABELS if self.gap(k, "high") is not None]
        return sorted(present, key=order)

    def gap_rows(self) -> list[charts.GapRow]:
        rows = [
            charts.GapRow(
                CLASS_LABELS[scope],
                False,
                not self.eligible(scope),
                self.gap(scope, "high"),
                self.gap(scope, "low"),
                self.gap(scope, "mid"),
            )
            for scope in self.classes()
        ]
        if known(self.gap("pooled", "high")):
            pooled = charts.GapRow(
                "Pooled estimate",
                True,
                False,
                self.gap("pooled", "high"),
                self.gap("pooled", "low"),
                self.gap("pooled", "mid"),
            )
            rows.insert(0, pooled)
        return rows


def name_of(hub: Row) -> str:
    return f"{hub['city']} {hub['iata']}"


def air_day(hub: Row) -> Row:
    return {
        "estimate": hub["air_day_estimate"],
        "ci_lo": hub["air_day_ci_lo"],
        "ci_hi": hub["air_day_ci_hi"],
    }


def clears_zero(row: Row | None) -> bool:
    return row is not None and known(row) and float(row["ci_lo"]) > 0


def build(data: Data, plan: Data) -> Data:
    """The ``view`` part of the context. Its keys are the keys of ``SOURCES``."""
    results = Results(data, plan)
    lead, rest = split_headline(data["meta"]["headline"])
    first, last = plan["period"]["first_month"], plan["period"]["last_month"]
    view: Data = {
        "level": results.level,
        "years": {"first": first[:4], "last": last[:4]},
        "load": {
            "high": percent(plan["load"]["high"]),
            "low": percent(plan["load"]["low"]),
        },
        "n_alternatives": plan["p"]["alternatives_total"],
        "power_airports": airports_needed(
            plan["crossq"]["no_band"], 0.8, plan["crossq"]["yes_level"]
        ),
        "headline_lead": lead,
        "headline_rest": rest,
        "verdicts": {k: VERDICT_LABELS.get(v, v) for k, v in _verdicts(data)},
        "limits": _limits(plan),
    }
    view |= _gaps(results)
    view |= _ledger(results)
    view |= _recovery(results)
    view |= _question(results)
    view |= _forest(results)
    view |= _method(results)
    view["receipt"] = _receipt(data)
    return view


def _verdicts(data: Data) -> list[tuple[str, str]]:
    verdicts = data["meta"]["verdicts"]
    return [(key, verdicts[key]) for key in ("p", "l", "q")]


def _limits(plan: Data) -> list[str]:
    return [
        "Cancelled, diverted and ground-held flights are invisible in tracked time, "
        "so the gap understates the full cost of bad weather.",
        "Tracked time runs from the first to the last message received. Where "
        "receivers hear the airport surface it can include taxi or de-icing time.",
        "Weather at the origin and upper winds are only partly controlled.",
        "A low cloud base with good visibility counts as clear weather, because "
        "clear hours are defined by visibility, weather codes and wind.",
        "The quiet months hold one winter and two springs. They also differ from "
        "busy months in fleet and carrier mix, so the comparison between them is "
        "an association.",
        "Airports in one country shared travel rules, so the airports are fewer "
        "independent points than their count suggests.",
        f"Load compares each month with the same month of {plan['baseline']['year']}, "
        "except where a neighbouring closure had moved traffic that year.",
    ]


# --- gaps by weather ---------------------------------------------------------


def _gaps(results: Results) -> Data:
    rows = results.gap_rows()
    kinds = [row for row in rows if not row.pooled]
    busy = sum(clears_zero(row.busy) for row in kinds)
    quiet = sum(clears_zero(row.quiet) for row in kinds)
    caption = (
        f"In busy months {busy} of {len(kinds)} kinds of bad weather show extra "
        f"minutes in the air with the interval above zero. In quiet months, "
        f"{quiet} of {len(kinds)} do."
    )
    desc = "; ".join(
        f"{row.label}, {band} months: "
        + (
            f"{minutes(reading['estimate'])} minutes, {results.level}% interval "
            f"{interval(reading)}"
            if reading is not None and known(reading)
            else charts.TOO_FEW
        )
        for row in rows
        for band, reading, _ in row.bands()
    )
    title = "Extra minutes in the air by kind of bad weather, busy and quiet months"

    prose = {CLASS_LABELS[key]: text for key, text in CLASS_PROSE.items()}
    names = {**CLASS_LABELS, "pooled": "Pooled estimate"}
    cells = []
    for scope in ["pooled", *results.classes()]:
        for band in ("high", "mid", "low"):
            cells.append((names[scope], band, results.gap(scope, band)))
    cells.append(
        (
            f"Placebo: weather {results.plan['placebo']['lag_days']} days later",
            "high",
            results.gap("pooled", "high", "placebo"),
        )
    )
    detail = table(
        ["Weather", "Months", "Gap, min", "Interval", "Flights", "Weeks", "Compared"],
        [
            [
                label,
                BAND_LABELS[band],
                minutes(row["estimate"]),
                interval(row),
                count(row["n_treated"]),
                count(row["treated_weeks"]),
                count(row["n_control"]),
            ]
            for label, band, row in cells
            if row is not None
        ],
        "Gap in time in the air by kind of weather and traffic level. Compared: "
        "arrivals in clear weather on the same routes.",
    )

    by_size = max(
        (row for row in kinds if row.busy is not None and known(row.busy)),
        key=lambda row: float((row.busy or {})["estimate"]),
        default=None,
    )
    gap: Data = {"caption": caption, "table": detail, "largest": None, "pooled": None}
    if by_size is not None and by_size.busy is not None:
        gap["largest"] = {
            "label": prose[by_size.label],
            **(_shown(by_size.busy) or {}),
        }
    pooled = results.gap("pooled", "high")
    if pooled is not None and known(pooled):
        members = [CLASS_PROSE[k] for k in results.classes()]
        inside = [m for m, k in zip(members, results.classes()) if results.eligible(k)]
        gap["pooled"] = {"members": join_words(inside), **(_shown(pooled) or {})}
    gap["descriptive"] = join_words(
        [CLASS_PROSE[k] for k in results.classes() if not results.eligible(k)]
    )
    return {
        "hero": Markup(charts.hero(rows, title, desc)),
        "chart1": Markup(charts.gap_chart(rows, title, desc)),
        "gap": gap,
        "shift": _shift(results),
    }


def _shown(row: Row | None) -> Data | None:
    """A reading as text, None when it could not be estimated."""
    if row is None or not known(row):
        return None
    return {
        "estimate": minutes(row["estimate"]),
        "interval": interval(row),
        "flights": count(row.get("n_treated")),
        "weeks": count(row.get("treated_weeks")),
    }


def _shift(results: Results) -> Data | None:
    """Busy minus quiet months, standardised by kind of weather."""
    difference = results.gap("l_standardised", "difference")
    high = results.gap("l_standardised", "high")
    low = results.gap("l_standardised", "low")
    if not (known(difference) and known(high) and known(low)):
        return None
    assert difference is not None and high is not None and low is not None
    rows = []
    for scope in results.classes():
        row = results.gap(f"l_class:{scope}", "difference")
        if row is not None and known(row):
            rows.append(
                [
                    CLASS_LABELS[scope],
                    minutes(row["estimate"]),
                    interval(row),
                    percent(row["weight"]),
                ]
            )
    mid = results.gap("l_standardised", "mid")
    return {
        "difference": _shown(difference),
        "high": minutes(high["estimate"]),
        "low": minutes(low["estimate"]),
        "mid": minutes(mid["estimate"]) if mid is not None and known(mid) else None,
        "settled": abs(difference["estimate"]) > 0
        and (difference["ci_lo"] > 0 or difference["ci_hi"] < 0),
        "table": table(
            ["Weather", "Busy minus quiet, min", "Interval", "Weight"],
            rows,
            "Difference in the gap by kind of weather, on routes flown in both "
            "periods. Weight: share of busy-month arrivals in that weather.",
        ),
    }


# --- air and ground per airport ----------------------------------------------


def _ledger(results: Results) -> Data:
    reliability = results.data["hubs"]["reliability"]
    needed = results.plan["h"]["reliability"]
    separable = reliability is not None and reliability >= needed
    traffic: dict[str, int] = defaultdict(int)
    for row in results.data["recovery"]["monthly"]:
        if row["month"].startswith(str(results.plan["selection"]["year"])):
            traffic[row["icao"]] += row["official_movements"]

    def order(hub: Row) -> tuple[float, str]:
        size = hub["air_day_estimate"] if separable else traffic[hub["icao"]]
        return (-float(size) if size is not None else 99.0, hub["icao"])

    ordered = sorted(results.study, key=order)
    pooled_air = results.variant("day_exposure", "P")
    pooled_ground = results.ground.get(("pooled", "high"))
    rows = [charts.LedgerRow(None, "All together", pooled_air, pooled_ground)] + [
        charts.LedgerRow(
            hub["icao"],
            name_of(hub),
            air_day(hub),
            results.ground.get((hub["icao"], "high")),
        )
        for hub in ordered
    ]
    total = len(ordered)
    air_up = sum(clears_zero(row.air) for row in rows[1:])
    ground_up = sum(clears_zero(row.ground) for row in rows[1:])
    title = "Extra minutes per arrival on bad-weather days, in the air and on the ground, by airport"
    desc = "; ".join(
        f"{row.label}: air {minutes((row.air or {}).get('estimate'))}, "
        f"ground {minutes((row.ground or {}).get('estimate'))}"
        for row in rows
    )
    body = []
    for hub in [*ordered, *(h for h in results.hubs if h["role"] != "study")]:
        ground = results.ground.get((hub["icao"], "high"))
        air = air_day(hub)
        body.append(
            [
                name_of(hub) + ("" if hub["role"] == "study" else " (reserve)"),
                minutes(air["estimate"]),
                interval(air),
                minutes(ground["estimate"]) if ground else "n/a",
                interval(ground) if ground else "n/a",
                f"{ground['delay_per_arrival_all_days']:.2f}" if ground else "n/a",
                percent(ground["share_days_with_delay"]) if ground else "n/a",
                minutes(hub["penalty_estimate"]),
                minutes(hub["penalty_shrunk"]),
            ]
        )
    shrunk = sorted(
        (hub for hub in results.study if hub["penalty_shrunk"] is not None),
        key=lambda hub: float(hub["penalty_shrunk"]),
    )
    raw = sorted(
        float(hub["penalty_estimate"])
        for hub in results.study
        if hub["penalty_estimate"] is not None
    )
    return {
        "chart2": {
            "svg": Markup(charts.ledger(rows, title, desc)),
            "caption": (
                f"Extra minutes in the air clear zero at {air_up} of {total} airports, "
                f"and extra minutes on the ground at {ground_up} of {total}."
            ),
            "order": (
                "Sorted by minutes in the air."
                if separable
                else f"Sorted by {results.plan['selection']['year']} traffic, because "
                "the differences between airports sit inside the noise."
            ),
            "table": table(
                [
                    "Airport",
                    "Air, min",
                    "Interval",
                    "Ground, min",
                    "Interval",
                    "Delay per arrival, all days",
                    "Days with delay",
                    "Air by hour of weather, min",
                    "Same, shrunk",
                ],
                body,
                "Bad-weather days against clear days of the same month, busy months.",
            ),
        },
        "ground": _shown(pooled_ground),
        "air_day": _shown(pooled_air),
        "spread": {
            "separable": separable,
            "reliability": f"{reliability:.2f}" if reliability is not None else "n/a",
            "needed": f"{needed:.1f}",
            "low": minutes(raw[0]) if raw else "n/a",
            "high": minutes(raw[-1]) if raw else "n/a",
            "first": name_of(shrunk[-1]) if shrunk else "n/a",
            "first_value": minutes(shrunk[-1]["penalty_shrunk"]) if shrunk else "n/a",
            "last": name_of(shrunk[0]) if shrunk else "n/a",
            "last_value": minutes(shrunk[0]["penalty_shrunk"]) if shrunk else "n/a",
        },
        "picker": _picker(results, pooled_air, pooled_ground),
    }


def _sentence(air: Row | None, ground: Row | None) -> str:
    parts = []
    if air is not None and known(air):
        parts.append(f"{minutes(air['estimate'])} minutes in the air")
    if ground is not None and known(ground):
        parts.append(
            f"{minutes(ground['estimate'])} minutes of flow-management delay per arrival"
        )
    if not parts:
        return "Too few flights to compare bad-weather days with clear days."
    return f"On adverse days: {' and '.join(parts)}, against clear days."


def _picker(results: Results, air: Row | None, ground: Row | None) -> Data:
    def cells(official: str, raw: str, a: Row | None, g: Row | None) -> list[str]:
        shown = [
            f"{minutes(r['estimate'])} ({interval(r)})" if r and known(r) else "n/a"
            for r in (a, g)
        ]
        return [official, raw, *shown]

    airports = {}
    for hub in sorted(results.study, key=lambda hub: str(hub["city"])):
        icao = hub["icao"]
        official = percent(results.summary[icao]["ratio_2022"])
        raw = percent(hub["ratio_opensky_raw_2022"])
        own_air, own_ground = air_day(hub), results.ground.get((icao, "high"))
        year = results.plan["r"]["annual_year"]
        airports[icao] = {
            "name": name_of(hub),
            "text": (
                f"{hub['city']}: {official} of its pre-shock baseline in {year} by "
                f"official counts, {raw} by raw tracks. {_sentence(own_air, own_ground)}"
            ),
            "cells": cells(official, raw, own_air, own_ground),
        }
    levels = [results.summary[hub["icao"]]["ratio_2022"] for hub in results.study]
    raws = [
        hub["ratio_opensky_raw_2022"]
        for hub in results.study
        if hub["ratio_opensky_raw_2022"] is not None
    ]

    def span(values: list[float]) -> str:
        return f"{percent(min(values))} to {percent(max(values))}" if values else "n/a"

    every = {
        "name": f"All {len(results.study)} airports",
        "text": (
            f"The {len(results.study)} airports together: {span(levels)} of the "
            f"pre-shock baseline in {results.plan['r']['annual_year']} by official "
            f"counts, {span(raws)} by raw tracks. {_sentence(air, ground)}"
        ),
        "cells": cells(span(levels), span(raws), air, ground),
    }
    return {"all": every, "airports": airports}


# --- recovery ----------------------------------------------------------------


def _recovery(results: Results) -> Data:
    start = f"{results.plan['selection']['year'] + 1}-01"
    official: dict[str, dict[str, float]] = defaultdict(dict)
    raw: dict[str, dict[str, float]] = defaultdict(dict)
    for row in results.data["recovery"]["monthly"]:
        official[row["icao"]][row["month"]] = row["ratio"]
    for row in results.data["capture"]:
        raw[row["icao"]][row["month"]] = row["ratio_opensky_raw"]
    months = sorted({m for by in official.values() for m in by if m >= start})
    study = sorted(
        results.study, key=lambda h: -results.summary[h["icao"]]["ratio_2022"]
    )
    panels = [
        charts.RecoveryPanel(
            hub["icao"],
            hub["city"],
            hub["iata"],
            months,
            [official[hub["icao"]].get(m) for m in months],
            [raw[hub["icao"]].get(m) for m in months],
            results.summary[hub["icao"]]["ratio_2022"],
            results.summary[hub["icao"]]["trough_month"],
            results.summary[hub["icao"]]["trough_ratio"],
        )
        for hub in study
    ]
    top = charts.recovery_top(panels)
    drawn = []
    gaps = []
    for hub, panel in zip(study, panels, strict=True):
        level = hub["ratio_opensky_raw_2022"]
        desc = (
            f"Lowest month {percent(panel.trough)} in {month_name(panel.trough_month)}. "
            f"Official level {percent(panel.level_2022)}, raw tracks {percent(level)}."
        )
        svg = charts.recovery_panel(panel, top, f"c3-{hub['icao']}", desc)
        drawn.append({"icao": hub["icao"], "svg": Markup(svg)})
        if level is not None:
            gaps.append((level - panel.level_2022, hub, level, panel.level_2022))
    over = [entry for entry in gaps if entry[0] > 0]
    widest = max(gaps, key=lambda entry: entry[0]) if gaps else None
    year = results.plan["r"]["annual_year"]
    caption = f"Raw track counts overstate the {year} level at {len(over)} of {len(study)} airports"
    caption += (
        f", by up to {widest[0] * 100:.0f} points ({widest[1]['city']})."
        if widest and widest[0] > 0
        else "."
    )
    summary = table(
        ["Airport", f"Official {year}", f"Raw tracks {year}", "Lowest", "In"]
        + [f"Back at {percent(results.plan['r']['recovered_ratio'])}"],
        [
            [
                name_of(hub),
                percent(results.summary[hub["icao"]]["ratio_2022"]),
                percent(hub["ratio_opensky_raw_2022"]),
                percent(results.summary[hub["icao"]]["trough_ratio"]),
                month_name(results.summary[hub["icao"]]["trough_month"]),
                month_name(results.summary[hub["icao"]]["first_month_80"]),
            ]
            for hub in study
        ],
        "Flights against the baseline year. Back: first month in which the trailing "
        "quarter stands at that level.",
    )
    monthly = table(
        ["Month", *(hub["iata"] for hub in study)],
        [
            [
                month,
                *(
                    f"{percent(official[hub['icao']].get(month))} "
                    f"/ {percent(raw[hub['icao']].get(month))}"
                    for hub in study
                ),
            ]
            for month in months
        ],
        "Monthly level, official counts / raw tracks.",
    )
    ordered = sorted(study, key=lambda h: results.summary[h["icao"]]["ratio_2022"])
    low, high = ordered[0], ordered[-1]
    return {
        "chart3": {"panels": drawn, "caption": caption, "tables": [summary, monthly]},
        "recovery": {
            "year": year,
            "over": len(over),
            "total": len(study),
            "low": f"{percent(results.summary[low['icao']]['ratio_2022'])} ({low['city']})",
            "high": f"{percent(results.summary[high['icao']]['ratio_2022'])} ({high['city']})",
            "widest": {
                "city": widest[1]["city"],
                "raw": percent(widest[2]),
                "official": percent(widest[3]),
            }
            if widest
            else None,
        },
    }


# --- the first question ------------------------------------------------------


def _question(results: Results) -> Data:
    source = results.data["original_question"]
    hubs = {hub["icao"]: hub for hub in results.hubs}
    margin = NormalDist().inv_cdf(0.5 + results.plan["inference"]["level"] / 2)
    points = [
        charts.QuestionPoint(
            row["icao"],
            name_of(hubs[row["icao"]]),
            hubs[row["icao"]]["iata"],
            row["x"],
            row["x"] - margin * row["x_se"],
            row["x"] + margin * row["x_se"],
            row["y"],
        )
        for row in source["points"]
        if row["x"] is not None and hubs[row["icao"]]["role"] == "study"
    ]
    stats = {row["variant"]: row for row in source["stats"]}
    main = stats["unshrunk"]
    r = _signed(main["r"])
    span = f"{_signed(main['ci95_lo'])} to {_signed(main['ci95_hi'])}"
    reading = {
        "yes": "airports with a smaller gap also recovered more traffic",
        "no": "no relation of a size this test could name",
        "inconclusive": "the interval is too wide to say",
        "not_assessable": "the data does not support reading this number",
    }[main["verdict"]]
    title = (
        "Extra minutes in bad weather before the shock against official traffic later"
    )
    desc = f"Correlation {r}, interval {span}, {main['n_airports']} airports."
    labels = {
        "unshrunk": "As registered",
        "shrunk": "Gaps shrunk toward the mean",
        "top25": "With the reserve airports",
        "base_2018": "Recovery against the year before the baseline",
        "base_mean": "Recovery against the mean of both years",
    }
    point_table = table(
        ["Airport", "Gap, sign flipped, min", "Flights", "Official level"],
        [
            [
                name_of(hubs[row["icao"]]),
                minutes(row["x"]),
                count(row["n_treated"]),
                percent(row["y"]),
            ]
            for row in source["points"]
        ],
        "Points of the chart, with the reserve airports.",
    )
    stat_table = table(
        ["Version", "Airports", "r", "Interval", "Rank correlation"]
        + ["Leaving one out", "Reliability", "Reading"],
        [
            [
                labels.get(row["variant"], row["variant"]),
                count(row["n_airports"]),
                _signed(row["r"]),
                f"{_signed(row['ci95_lo'])} to {_signed(row['ci95_hi'])}",
                _signed(row["spearman"]),
                f"{_signed(row['loo_min'])} to {_signed(row['loo_max'])}",
                _signed(row["reliability"]),
                VERDICT_LABELS[row["verdict"]],
            ]
            for row in source["stats"]
        ],
        "The correlation under every registered version.",
    )
    return {
        "chart4": {
            "svg": Markup(charts.question_chart(points, title, desc)),
            "caption": f"Across {main['n_airports']} airports the correlation is {r} "
            f"({results.level}% interval {span}): {reading}.",
            "tables": [point_table, stat_table],
        },
        "question": {
            "n": main["n_airports"],
            "verdict": VERDICT_LABELS[main["verdict"]],
        },
    }


def _signed(value: float | None) -> str:
    if value is None:
        return "n/a"
    text = f"{abs(value):.2f}"
    return f"{MINUS}{text}" if value < 0 and text != "0.00" else text


# --- sensitivity -------------------------------------------------------------


def _forest(results: Results) -> Data:
    rows = results.data["sensitivity"]
    plan = results.plan

    def entries(test: str) -> list[charts.ForestRow]:
        return [
            charts.ForestRow(
                row["label"],
                row["role"] == "decision",
                row["estimate"],
                row["ci_lo"],
                row["ci_hi"],
                is_range=row["variant"] == "leave_one_out",
            )
            for row in rows
            if row["test"] == test
        ]

    def held(test: str) -> str:
        alternatives = [
            row
            for row in rows
            if row["test"] == test
            and row["role"] == "decision"
            and row["variant"] != plan["primary"]["id"]
        ]
        return f"{sum(row['holds'] for row in alternatives)} of {len(alternatives)}"

    checks = []
    placebo = results.gap("pooled", "high", "placebo")
    if placebo is not None:
        label = f"Weather of {plan['placebo']['lag_days']} days later (placebo)"
        checks.append(_check(label, True, placebo))
    for scope in results.classes():
        departure = results.gap(scope, "high", "departure")
        if departure is not None:
            label = f"Departures, {CLASS_LABELS[scope].lower()}"
            candidate = scope in plan["weather"]["candidate_classes"]
            checks.append(_check(label, candidate, departure))
    groups = [
        charts.ForestGroup("Busy months", entries("P"), plan["p"]["min_estimate"]),
        charts.ForestGroup(
            "Busy months minus quiet months", entries("L"), plan["l"]["min_estimate"]
        ),
        charts.ForestGroup("Checks that should sit near zero", checks),
    ]
    title = "Every registered version of the two tests, with the checks"
    desc = "; ".join(
        f"{group.title}, {row.label}: {minutes(row.estimate)}"
        for group in groups
        for row in group.rows
    )
    detail = table(
        ["Test", "Version", "In the rule", "Estimate, min", "Interval", "Flights"]
        + ["Weeks", "Holds"],
        [
            [
                "Busy" if row["test"] == "P" else "Busy minus quiet",
                row["label"],
                "yes" if row["role"] == "decision" else "no",
                minutes(row["estimate"]),
                interval(row),
                count(row["n_treated"]),
                count(row["treated_weeks"]),
                "yes" if row["holds"] else "no",
            ]
            for row in rows
        ],
        "All registered versions.",
    )
    return {
        "chart5": {
            "svg": Markup(charts.forest(groups, title, desc)),
            "caption": f"The busy-month gap held in {held('P')} alternatives, and the "
            f"busy-minus-quiet difference in {held('L')}.",
            "table": detail,
            "threshold": f"{plan['p']['min_estimate']:g}",
        }
    }


def _check(label: str, decides: bool, row: Row) -> charts.ForestRow:
    return charts.ForestRow(label, decides, row["estimate"], row["ci_lo"], row["ci_hi"])


# --- method and receipts -----------------------------------------------------


def _method(results: Results) -> Data:
    data = results.data
    hubs = {hub["icao"]: hub for hub in results.hubs}

    def passed(flag: bool | None) -> str:
        return "n/a" if flag is None else "pass" if flag else "fail"

    eligibility = []
    for row in data["validation"]["classes"]:
        gap = results.gap(row["class"], "high") or {}
        flags = gap.get("eligibility") or {}
        eligibility.append(
            [
                CLASS_LABELS.get(row["class"], row["class"]),
                f"{row['lift']:.1f}",
                f"{row['delay_per_arrival_benign']:.2f}",
                f"{row['delay_per_arrival_marginal']:.2f}",
                f"{row['delay_per_arrival_adverse']:.2f}",
                count(row["weather_days"]),
                passed(flags.get("lift")),
                passed(flags.get("treated_weeks")),
                passed(flags.get("wind")),
                "yes" if gap.get("eligible") else "no",
            ]
        )
    selection = [
        [
            str(rank),
            f"{row['city']} {row['iata']}",
            row["country"],
            count(row["movements_2019"]),
            "yes" if row["in_scope"] else "no",
            "yes" if row["passes_continuity"] else "no",
            row["role"] or "none",
            row["reason"] or "",
        ]
        for rank, row in enumerate(data["selection"], 1)
    ]
    out = [
        f"{hubs[row['icao']]['city']} {row['year']} ({percent(row['unknown_share'])})"
        for row in data["validation"]["coverage"]
        if not row["in_weather_analysis"] and row["icao"] in hubs
    ]
    year = results.plan["selection"]["year"]
    return {
        "eligibility": table(
            ["Kind", "Lift", "Clear day", "Marginal day", "Bad day", "Bad days"]
            + ["Delay check", "Weeks check", "Wind check", "Pooled"],
            eligibility,
            "Lift: share of weather-coded delay over share of arrivals on those days. "
            "Clear, marginal and bad day: delay per arrival in minutes.",
        ),
        "selection": table(
            ["Rank", "Airport", "Country", f"Flights {year}", "In scope"]
            + ["Continuous", "Role", "Reason"],
            selection,
            f"The largest reporting airports of {year} by official movements.",
        ),
        "coverage": {
            "excluded": join_words(out),
            "limit": percent(results.plan["weather"]["max_unknown_share_airport_year"]),
        },
        "funnel": _funnel(results),
    }


def _funnel(results: Results) -> Data:
    totals: dict[tuple[str, str], int] = defaultdict(int)
    study = {hub["icao"] for hub in results.study}
    for row in results.data["funnel"]:
        if row["icao"] in study:
            totals[row["step"], row["group"]] += row["n"]
    groups = {"adverse": "bad weather", "benign": "clear weather", "other": "other"}
    first = next(iter(STEP_LABELS))

    def share(step: str, group: str) -> float:
        return totals[step, group] / max(totals[first, group], 1)

    rows = [
        [
            label,
            *(
                f"{count(totals[step, group])} ({percent(share(step, group))})"
                for group in groups
            ),
        ]
        for step, label in STEP_LABELS.items()
    ]
    limit = results.plan["funnel"]["survival_gap_points"]
    widest = max(
        STEP_LABELS,
        key=lambda step: abs(share(step, "adverse") - share(step, "benign")),
    )
    points = (share(widest, "adverse") - share(widest, "benign")) * 100
    return {
        "table": table(
            ["Step", *(f"Arrivals, {name}" for name in groups.values())],
            rows,
            "Arrivals left after each filter, all study airports and years.",
        ),
        "points": f"{abs(points):.1f}",
        "step": STEP_LABELS[widest].lower(),
        "direction": "fewer" if points < 0 else "more",
        "stated": abs(points) > limit,
        "limit": limit,
    }


def _receipt(data: Data) -> Data:
    """Run facts for the receipt line. A missing receipt leaves its part out."""
    run: Data = data.get("run") or {}
    caught = data.get("mutations") or []
    dbt = run.get("dbt") or {}
    built = run.get("built_at")
    sha = run.get("git_sha")
    rows = run.get("rows") or {}
    years = sorted({year for by_year in rows.values() for year in by_year})
    stages = run.get("minutes") or {}
    return {
        "date": built[:10] if built else None,
        "sha": sha,
        "short": sha[:7] if sha else None,
        "dirty": bool(run.get("dirty")),
        "data_tests": dbt.get("pass"),
        "failed": dbt.get("error"),
        "code_tests": (run.get("pytest") or {}).get("passed"),
        "defects": len(caught) or None,
        "caught": sum(bool(row["caught"]) for row in caught),
        "minutes": f"{sum(stages.values()):.0f}" if stages else None,
        "machine": run.get("machine"),
        "stages": table(
            ["Stage", "Minutes"],
            [[stage, f"{value:.1f}"] for stage, value in stages.items()],
            "Time per stage of the last run.",
        )
        if stages
        else None,
        "rows": table(
            ["Layer", *years],
            [
                [layer, *(count(by_year.get(year)) for year in years)]
                for layer, by_year in rows.items()
            ],
            "Rows per layer and year.",
        )
        if rows
        else None,
        "mutations": table(
            ["Planted defect", "Test that must fail", "Caught"],
            [
                [
                    row["break"],
                    row["expected_failing_test"],
                    "yes" if row["caught"] else "no",
                ]
                for row in caught
            ],
            "Defects planted on purpose.",
        )
        if caught
        else None,
    }


# --- the approach page -------------------------------------------------------


def approach_data(data: Data, plan: Data) -> Data:
    """The payload of the 3D page, in the shape of ``approach/README.md``."""
    results = Results(data, plan)

    def reading(scope: str, band: str) -> Data | None:
        row = results.gap(scope, band)
        if row is None or not known(row):
            return None
        return {
            "estimate": row["estimate"],
            "ci_lo": row["ci_lo"],
            "ci_hi": row["ci_hi"],
            "n_flights": row["n_treated"],
        }

    def note(scope: str) -> str | None:
        if results.eligible(scope):
            return None
        if scope in plan["weather"]["descriptive_classes"]:
            return (
                "Descriptive only: strong wind at the airport moves with the upper "
                "winds that change flight time."
            )
        return "Descriptive only: this kind did not pass the checks before pooling."

    pooled = [CLASS_LABELS[k] for k in results.classes() if results.eligible(k)]
    label = (
        join_words([pooled[0], *(name.lower() for name in pooled[1:])])
        if pooled
        else "Pooled"
    )
    difference = results.gap("l_standardised", "difference")
    n_study = data["meta"]["counts"]["n_study"]
    airports = (
        f"Europe's {n_study} busiest airports"
        if data["meta"]["data_kind"] == "full"
        else f"{n_study} invented airports"
    )
    first = plan["period"]["first_month"][:4]
    last = plan["period"]["last_month"][:4]
    return {
        "schema": 1,
        "data_kind": data["meta"]["data_kind"],
        "finding_url": "../",
        "interval_level": results.level,
        "headline": data["meta"]["headline"],
        "question": (
            "How many more minutes do flights spend in the air when they land in bad "
            f"weather at one of {airports}, compared with the same route in clear "
            "weather that month? And is the gap smaller in quiet months?"
        ),
        "scope": {
            "airports": f"{airports[0].upper()}{airports[1:]}",
            "period": f"{first} to {last}",
        },
        "bands": {
            "busy": {
                "label": "Busy months",
                "definition": "when the airport handled at least "
                f"{percent(plan['load']['high'])} of its baseline traffic",
            },
            "quiet": {
                "label": "Quiet months",
                "definition": "when the airport handled under "
                f"{percent(plan['load']['low'])} of its baseline traffic",
                "limit": "The quiet months hold one winter and two springs, and they "
                "also differ in fleet and carrier mix.",
            },
        },
        "classes": [
            {
                "key": scope,
                "label": CLASS_LABELS[scope],
                "role": "pooled" if results.eligible(scope) else "descriptive",
                "note": note(scope),
                "busy": reading(scope, "high"),
                "quiet": reading(scope, "low"),
            }
            for scope in results.classes()
        ],
        "pooled": {
            "label": f"{label} together" if len(pooled) > 1 else label,
            "busy": reading("pooled", "high"),
            "quiet": reading("pooled", "low"),
            "difference": {
                key: difference[key] for key in ("estimate", "ci_lo", "ci_hi")
            }
            if difference is not None and known(difference)
            else None,
        },
        "limits": [
            "Cancelled, diverted and ground-held flights are invisible in tracked time.",
            "Upper winds and weather at the origin are only partly controlled.",
        ],
    }
