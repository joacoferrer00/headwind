"""Everything the page derives from the result files, as one template context.

The templates get the result files under their own names (``meta``, ``recovery``
and so on), the registered thresholds as ``plan`` and the values built here as
``view``. ``SOURCES`` names the files behind every key of ``view``, so a number
on the page leads back to an export without reading this module.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from statistics import NormalDist
from typing import Any, Final

from markupsafe import Markup, escape

from headwind.site import charts
from headwind.site.charts import TOO_FEW, count, interval, known, minutes, percent
from headwind.site.svg import MINUS

Row = dict[str, Any]
Data = dict[str, Any]

CLASS_LABELS: Final = {
    "thunderstorm": "Thunderstorm",
    "snow_ice": "Snow or ice",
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
# What each kind means at the airport, for the opening block.
CLASS_MEANING: Final = {
    "thunderstorm": "a thunderstorm at the airport",
    "snow_ice": "snow or ice",
    "low_visibility": "visibility under {visibility} metres",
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
# The same bands inside the description of a chart.
LEVEL_WORDS: Final = {
    "busy": "busy months",
    "between": "months in between",
    "quiet": "quiet months",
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
# Why the first test is inconclusive, after "inconclusive, because".
P_REASONS: Final = {
    "no_eligible_class": "no kind of weather passed the checks required before pooling",
    "placebo": "the rerun with later weather did not pass",
    "alternatives": "it held in too few of the alternative definitions",
    "negative": "the gap came out below zero",
    "straddles_threshold": "the interval is too wide to settle it",
}
# Why an airport is in or out of the study, by the ``reason`` of selection.json.
SELECTION_REASONS: Final = {
    "selected": "among the largest in scope",
    "reserve": "next in line, used only to widen the sample",
    "below_reserve": "smaller than the last reserve airport",
    "out_of_scope": "outside the scope ({scope})",
    "fails_continuity": "did not report a full year of regular traffic",
}

# Names of the versions in the sensitivity chart, in the words of the page. The
# registered labels stay in sensitivity.json. ``{visibility}`` is filled per scheme.
VERSION_LABELS: Final = {
    "primary": "The version in the headline",
    "lenient": "Looser weather thresholds (visibility under {visibility} m, "
    "thunderstorms nearby and light snow count)",
    "strict": "Stricter weather thresholds (visibility under {visibility} m)",
    "hour_only": "Weather of the arrival hour only",
    "pre_shock_high": "Calendar periods in place of traffic levels",
    "calendar_low": "Calendar periods in place of traffic levels",
    "day_exposure": "By whole day, the measure of Air and ground",
    "control_any_benign": "Compared with every clear-weather arrival, bad days "
    "included",
    "drop_top1pct_dates": "Without the {top_dates} of dates with most bad-weather "
    "arrivals",
    "leave_one_out": "Leave one airport out (range over the {n_study} airports)",
    "top25": "With the reserve airports ({n_all} in all)",
}
# Names of the versions of the first question. A row without one fails the build.
QUESTION_LABELS: Final = {
    "unshrunk": "As in the analysis plan",
    "shrunk": "Gaps shrunk toward the mean",
    "top25": "With the reserve airports",
    "base_2018": "Recovery against the year before the baseline",
    "base_mean": "Recovery against the mean of both years",
    "class_standardised": "Each kind of weather weighted the same at every airport",
}
ADDED: Final = "Added check: "
# What ``treated_weeks`` counts in the versions with wider clusters.
CLUSTER_UNITS: Final = {
    "cluster_2week": "two-week blocks",
    "cluster_month": "calendar months",
    "high_after_shock_minus_low_cluster_month": "calendar months",
}
# The busy months split at the shock. It answers another question than the test
# whose ``test`` code it carries, so it gets a panel of its own.
SPLIT: Final = "high_band_before_minus_after"
# Busy months after the shock against quiet months. It leaves out the busy months from
# before the shock. The two sides still lie in different years.
SAME_ERA: Final = "high_after_shock_minus_low"
# The same contrast with its own later-weather check taken off.
SAME_ERA_NET: Final = f"{SAME_ERA}_net_of_placebo"
# The difference with its own later-weather check taken off.
NET: Final = "difference_net_of_placebo"

# A row over all airports that has no figure in one column of the ledger.
NO_FIGURE: Final = "not computed"
# A check passed by less than this many minutes is commented on the page. It
# changes the wording and no verdict.
NARROW_MARGIN: Final = 0.1

# A correlation interval that ends closer to zero than this is called thin on the
# page. It changes the wording and no verdict.
THIN_R: Final = 0.05

# The checks print two decimals: one would show the same figure on both sides of
# their threshold.
CHECK_PLACES: Final = 2

# Key of ``view`` -> result files (without .json) it is computed from. ``plan``
# is analysis/prereg.toml. The receipts are ``run`` and ``mutations``.
SOURCES: Final[dict[str, tuple[str, ...]]] = {
    "level": ("plan",),
    "years": ("plan",),
    "load": ("plan",),
    "n_alternatives": ("plan",),
    "scope": ("plan",),
    "calendar": ("recovery", "hubs"),
    "headline_lead": ("meta",),
    "headline_rest": ("meta",),
    "caution": ("penalty", "meta", "sensitivity", "plan"),
    "clusters": ("sensitivity", "meta"),
    "base": ("penalty", "meta"),
    "scale": ("penalty", "meta"),
    "hero": ("penalty", "meta"),
    "chart1": ("penalty",),
    "gap": ("penalty", "meta", "sensitivity", "plan"),
    "shift": ("penalty", "meta", "sensitivity", "recovery", "hubs", "plan"),
    "chart2": ("hubs", "ground", "sensitivity", "recovery"),
    "pooled_days": ("hubs", "recovery", "penalty"),
    "ground": ("ground",),
    "ground_quiet": ("ground",),
    "air_day": ("sensitivity",),
    "air_day_kinds": ("penalty",),
    "spread": ("hubs", "plan"),
    "chart6": ("hubs", "plan"),
    "chart3": ("recovery", "capture"),
    "monthly_csv": ("recovery", "capture"),
    "recovery": ("recovery", "hubs"),
    "chart4": ("original_question", "hubs", "plan"),
    "question": ("original_question", "plan"),
    "chart5": ("sensitivity", "penalty", "meta", "plan"),
    "narrow_pass": ("penalty", "meta", "plan"),
    "picker": ("recovery", "hubs", "ground", "sensitivity", "plan"),
    "eligibility": ("penalty", "validation"),
    "day_delay": ("validation",),
    "selection": ("selection", "plan"),
    "coverage": ("validation", "hubs"),
    "funnel": ("funnel", "hubs", "plan"),
    "receipt": ("run", "mutations", "meta"),
    "verdicts": ("meta", "original_question", "sensitivity"),
    "limits": ("plan", "recovery", "hubs", "sensitivity", "meta"),
    "by_design": ("plan",),
}


def measured(value: float | None, places: int = 1) -> str:
    """An estimate in a table. A null one was measured on too few flights."""
    return TOO_FEW if value is None else minutes(value, places=places)


def decimals(value: float | None, places: int) -> str:
    return "n/a" if value is None else f"{value:.{places}f}"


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


def set_headline(sentence: str, strong: bool = False) -> Markup:
    """The registered sentence with its interval set light and its gap set strong.

    Only markup is added: the words stay those of the result file.
    """
    text = str(escape(sentence))
    if strong:
        gap = rf"[{MINUS}-]?\d+\.\d (?:more )?minutes"
        text = re.sub(gap, r"<strong>\g<0></strong>", text, count=1)
    ci = r"\([^()]*\d% CI[^()]*\)\.?"
    return Markup(re.sub(ci, r'<span class="ci">\g<0></span>', text))


def join_words(words: list[str]) -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def airports_needed(r: float, power: float, level: float) -> int:
    """Sample size at which a correlation ``r`` is found (Fisher approximation)."""
    z = NormalDist().inv_cdf
    total = z(0.5 + level / 2) + z(power)
    return math.ceil((total / math.atanh(r)) ** 2 + 3)


def power(r: float, n: int, level: float) -> float:
    """Chance that ``n`` points find a correlation ``r`` (Fisher approximation)."""
    normal = NormalDist()
    shift = math.atanh(r) * math.sqrt(n - 3)
    return normal.cdf(shift - normal.inv_cdf(0.5 + level / 2))


def is_added(row: Row, fallback: bool = False) -> bool:
    """Written after the first results. ``fallback`` answers for a row whose file
    carries no ``registered`` flag."""
    return row.get("registered", not fallback) is False


def late(text: str) -> str:
    """The text marked as written after the first results."""
    return f"{ADDED}{text[0].lower()}{text[1:]}"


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

    def holding(self, test: str) -> tuple[int, int]:
        """How many alternative definitions of a test hold, and out of how many."""
        rows = [
            row
            for row in self.data["sensitivity"]
            if row["test"] == test
            and row["role"] == "decision"
            and row["variant"] != self.plan["primary"]["id"]
        ]
        return sum(bool(row["holds"]) for row in rows), len(rows)

    def eligible(self, scope: str) -> bool:
        row = self.gap(scope, "high")
        return bool(row and row["eligible"])

    def same_routes(self) -> tuple[Row, Row, Row] | None:
        """Busy, quiet and their difference on the routes flown in both periods.

        None when the headline makes no statement on that basis.
        """
        if self.data["meta"]["verdicts"]["l"] in ("not_read", "not_assessable"):
            return None
        found = [
            row
            for band in ("high", "low", "difference")
            if (row := self.gap("l_standardised", band)) is not None and known(row)
        ]
        return (found[0], found[1], found[2]) if len(found) == 3 else None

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
                "Pooled, every route",
                True,
                False,
                self.gap("pooled", "high"),
                self.gap("pooled", "low"),
                self.gap("pooled", "mid"),
            )
            rows.insert(0, pooled)
        return rows


def name_of(airport: Row) -> str:
    """City and IATA code. An airport outside the study tables has its ICAO code."""
    return f"{airport['city']} {airport['iata'] or airport['icao']}"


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
        "headline_lead": set_headline(lead, strong=True),
        "headline_rest": set_headline(rest),
        "base": _shown(results.gap("pooled", "high")),
        "scale": _scale(results),
        "caution": _caution(results),
        "clusters": _clusters(results),
        "verdicts": _verdicts(results),
        "scope": _scope(plan),
        "calendar": _calendar(results),
        "limits": _limits(results),
    }
    view |= _gaps(results)
    view |= _ledger(results)
    view |= _recovery(results)
    view |= _question(results)
    view |= _forest(results)
    view |= _method(results)
    view["receipt"] = _receipt(data)
    return view


def _verdicts(results: Results) -> Data:
    data = results.data
    verdicts = data["meta"]["verdicts"]
    labels = {key: VERDICT_LABELS[verdicts[key]] for key in ("p", "l", "q")}
    if verdicts["p_reason"] is not None:
        labels["p"] += f", because {P_REASONS[verdicts['p_reason']]}"
    if _unseparated(results):
        labels["l"] = (
            "yes by the rule of the plan; the added checks cannot separate a traffic "
            "effect from the pandemic period"
        )
    r = _main_row(data)["r"]
    if verdicts["q"] == "yes" and r is not None and r < 0:
        # The rule asks for a relation of either sign, the question for one.
        labels["q"] = "the correlation points in the opposite direction"
    return labels


def _scale(results: Results) -> Data | None:
    """The gap of the headline as aircraft-hours, over the arrivals behind it."""
    row = results.gap("pooled", "high")
    if results.data["meta"]["verdicts"]["p"] != "yes" or row is None or not known(row):
        return None

    def hours(value: float) -> str:
        """Three significant figures are more than the interval supports."""
        return count(int(round(value * row["n_treated"] / 60, -1)))

    return {
        "total": hours(row["estimate"]),
        "total_interval": f"{hours(row['ci_lo'])} to {hours(row['ci_hi'])}",
    }


def _scope(plan: Data) -> str:
    names = [name.removesuffix("-27") for name in plan["selection"]["scope"]]
    return "the " + join_words(["the UK" if name == "UK" else name for name in names])


def _calendar(results: Results) -> Data:
    """When the study airports were quiet and busy, from their monthly bands.

    A month belongs to a band when more than half of the airports are in it.
    """
    study = {hub["icao"] for hub in results.study}
    bands: dict[str, Counter[str]] = defaultdict(Counter)
    for row in results.data["recovery"]["monthly"]:
        if row["icao"] in study:
            bands[row["month"]][row["load_band"]] += 1
    months = sorted(bands)

    def spells(band: str) -> str:
        found: list[list[str]] = []
        open_spell = False
        for month in months:
            inside = bands[month][band] * 2 > len(study)
            if inside and not open_spell:
                found.append([month, month])
            elif inside:
                found[-1][1] = month
            open_spell = inside
        return join_words(
            [
                month_name(a) if a == b else f"{month_name(a)} to {month_name(b)}"
                for a, b in found
            ]
        )

    busy, quiet = spells("high"), spells("low")
    both = sum(bool(bands[m]["high"] and bands[m]["low"]) for m in months)
    parts = []
    if busy and quiet:
        parts.append(f"busy months are mostly {busy}, and quiet ones {quiet}.")
        parts.append(
            f"Only {both} of {len(months)} months hold a busy and a quiet airport."
            if both
            else "No month holds a busy and a quiet airport."
        )
        parts.append(
            "So anything else that changed with the pandemic, fleet and carrier mix "
            "included, moves with traffic."
        )
    else:
        parts.append(
            "busy and quiet months fall in different years, so they also differ in "
            "fleet and carrier mix."
        )
    return {"busy": busy, "quiet": quiet, "limit": " ".join(parts)}


def _clusters(results: Results) -> Data | None:
    """How far weeks are from independent, and what wider units do to the intervals.

    None unless neighbouring weeks go together and both intervals widen.
    """
    link = (results.data["meta"].get("clustering") or {}).get("week_lag1_r")
    if link is None or link <= 0:
        return None
    wider = {}
    for test in ("P", "L"):
        week = results.variant(results.plan["primary"]["id"], test)
        month = results.variant("cluster_month", test)
        if week is None or month is None or not (known(week) and known(month)):
            return None
        ratio = (month["ci_hi"] - month["ci_lo"]) / (week["ci_hi"] - week["ci_lo"])
        if ratio <= 1:
            return None
        wider[test.lower()] = percent(ratio - 1)
    return {"r": _signed(link), **wider}


def _baseline_limit(results: Results) -> str:
    """The baseline year, and the study airports the plan gives another one."""
    baseline = results.plan["baseline"]
    text = (
        f"Traffic levels compare each month with the same month of {baseline['year']}."
    )
    names = {hub["icao"]: name_of(hub) for hub in results.study}
    for change in baseline.get("overrides", []):
        if change["icao"] not in names:
            continue
        year = change["year"]
        first, last = (
            month_name(f"{year}-{month:02d}").rsplit(" ", 1)[0]
            for month in (min(change["months"]), max(change["months"]))
        )
        text += (
            f" {names[change['icao']]} takes {first} to {last} from {year}: "
            f"{change['reason'][0].lower()}{change['reason'][1:]}"
        )
    return text


def _landing_hour_limit(results: Results) -> str:
    """Exposure is read at the actual landing, which the outcome itself can move."""
    text = (
        "The weather hour is the hour of the actual landing. A flight that spends "
        "longer in the air lands later, so its own delay can change the weather it is "
        "matched to."
    )
    day = results.variant("day_exposure", "P")
    if day is not None and known(day):
        text += (
            " The whole-day version depends least on that hour and reads "
            f"{_with_interval(day)}; it also counts the clear hours of bad days."
        )
    return text


def _limits(results: Results) -> list[str]:
    clusters = _clusters(results)
    apart = _calendar(results)["limit"]
    return [
        "Cancelled, diverted and ground-held flights are invisible in tracked time, "
        "so the gap leaves out part of what bad weather costs.",
        "Tracked time runs from the first to the last message received. Where "
        "receivers hear the airport surface it can include taxi or de-icing time.",
        _landing_hour_limit(results),
        "Weather at the origin and upper winds are only partly controlled.",
        "A low cloud base with good visibility counts as clear weather, because "
        "clear hours are defined by visibility, weather codes and wind.",
        f"{apart[0].upper()}{apart[1:]} The comparison between them is an association.",
        *(
            [
                "Intervals treat weeks as independent, and neighbouring weeks go "
                f"together (correlation {clusters['r']} for the busy-month gap), so they are too narrow. With "
                "calendar months as the unit, the interval of the busy-month gap is "
                f"{clusters['p']} wider and that of the busy against quiet difference "
                f"{clusters['l']} wider."
            ]
            if clusters
            else []
        ),
        "Airports in one country shared travel rules, so the airports are fewer "
        "independent points than their count suggests.",
        _baseline_limit(results),
    ]


# --- gaps by weather ---------------------------------------------------------


def _gaps(results: Results) -> Data:
    rows = results.gap_rows()
    kinds = [row for row in rows if not row.pooled]
    busy = sum(clears_zero(row.busy) for row in kinds)
    quiet = sum(clears_zero(row.quiet) for row in kinds)
    if busy == quiet == len(kinds) > 0:
        caption = (
            "Every kind of bad weather shows extra minutes in the air, in busy and in "
            "quiet months, and every interval lies above zero."
        )
    else:
        caption = (
            f"The interval lies above zero for {busy} of {len(kinds)} kinds of bad "
            f"weather in busy months and for {quiet} of {len(kinds)} in quiet months."
        )
    desc = "; ".join(
        _in_words(f"{row.label}, {LEVEL_WORDS[band]}", reading, results.level)
        for row in rows
        for band, reading, _ in row.levels()
    )
    title = "Extra minutes in the air by kind of bad weather, busy and quiet months"

    names = {**CLASS_LABELS, "pooled": "Pooled, every route"}
    cells = []
    for scope in ["pooled", *results.classes()]:
        for band in ("high", "mid", "low"):
            cells.append((names[scope], band, results.gap(scope, band)))
    lag = results.plan["placebo"]["lag_days"]
    for band in ("high", "mid", "low"):
        row = results.gap("pooled", band, "placebo")
        if row is not None:
            name = f"Should read zero: pooled, weather of {lag} days later (placebo)"
            added = is_added(row, fallback=band != "high")
            cells.append((late(name) if added else name, band, row))
    detail = table(
        ["Weather", "Months", "Gap, min", "Interval", "Arrivals", "Weeks", "Compared"],
        [
            [
                label,
                BAND_LABELS[band],
                measured(row["estimate"]),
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

    gap: Data = {"caption": caption, "table": detail, "pooled": None}
    pooled = results.gap("pooled", "high")
    inside = [CLASS_PROSE[k] for k in results.classes() if results.eligible(k)]
    outside = [CLASS_PROSE[k] for k in results.classes() if not results.eligible(k)]
    if pooled is not None and known(pooled):
        gap["pooled"] = {
            "members": join_words(inside),
            "several": len(inside) > 1,
            "parts": join_words(
                [
                    f"{_with_interval(row)} in {CLASS_PROSE[scope]}"
                    for scope in results.classes()
                    if results.eligible(scope)
                    and (row := results.gap(scope, "high")) is not None
                    and known(row)
                ]
            ),
            "reading": _pooled_reading(results),
            "wider": _by_month(results, "P"),
            **(_shown(pooled) or {}),
        }
    gap["means"] = _meaning(results) if gap["pooled"] else None
    gap["eligible"] = join_words(inside)
    gap["descriptive"] = join_words(outside)
    gap["apart"] = _apart(results) if inside else None
    return {
        "hero": _hero(results),
        "chart1": Markup(charts.gap_chart(rows, title, desc)),
        "gap": gap,
        "shift": _shift(results),
    }


def _meaning(results: Results) -> str:
    """The pooled kinds of weather, defined."""
    limit = count(results.plan["weather"]["primary"]["low_visibility_below_m"])
    kinds = [k for k in CLASS_MEANING if results.eligible(k)]
    return " or ".join(CLASS_MEANING[k].format(visibility=limit) for k in kinds)


def _with_interval(row: Row, places: int = 1) -> str:
    return f"{minutes(row['estimate'], places=places)} ({interval(row, places=places)})"


def _in_words(name: str, reading: Row | None, level: int, places: int = 1) -> str:
    """One mark of a chart as text, for its description."""
    if reading is None or not known(reading):
        return f"{name}: {TOO_FEW}"
    return (
        f"{name}: {minutes(reading['estimate'], places=places)} minutes, "
        f"{level}% interval {interval(reading, places=places)}, "
        f"{count(reading['n_treated'])} arrivals"
    )


def _hero(results: Results) -> Data:
    """The opening chart with its description and table, all from one list of rows."""
    rows = _hero_rows(results)
    places = charts.HERO_PLACES
    apart = [
        CLASS_PROSE[k]
        for k in results.classes()
        if CLASS_LABELS[k] not in {row.group for row in rows}
    ]
    desc = "; ".join(
        _in_words(
            f"{row.group}, {LEVEL_WORDS[row.band]}", row.reading, results.level, places
        )
        for row in rows
    )
    detail = table(
        ["Weather", "Months", "Gap, min", "Interval", "Arrivals", "Weeks", "Compared"],
        [
            [
                row.group,
                BAND_LABELS["difference"] if row.band == "difference" else row.band,
                measured(row.reading["estimate"], places),
                interval(row.reading, places=places),
                count(row.reading["n_treated"]),
                count(row.reading["treated_weeks"]),
                count(row.reading["n_control"]),
            ]
            for row in rows
            if row.reading is not None
        ],
        "The rows of this chart. Arrivals and weeks: arrivals in bad weather. "
        "Compared: arrivals in clear weather on the same routes.",
    )
    title = "Extra minutes in the air in bad weather, busy and quiet months"
    return {
        "svg": Markup(charts.hero(rows, title, desc)),
        "table": detail,
        "same_routes": any(row.band == "difference" for row in rows),
        "descriptive": any(row.descriptive for row in rows),
        "apart": join_words(apart),
    }


def _hero_rows(results: Results) -> list[charts.HeroRow]:
    """The estimates of the headline first, then the kinds of weather they pool.

    The first sentence counts every route. The second compares busy and quiet
    months on the routes flown in both, a separate pair of rows of penalty.json.
    Without a pooled estimate every kind is drawn, as descriptive.
    """
    rows = []
    busy, quiet = results.gap("pooled", "high"), results.gap("pooled", "low")
    has_pooled = known(busy)
    if has_pooled:
        rows.append(charts.HeroRow("Pooled, every route", "busy", busy, pooled=True))
        same = results.same_routes()
        if same is None:
            quiet_row = charts.HeroRow(
                "Pooled, every route", "quiet", quiet, pooled=True
            )
            rows.append(quiet_row)
        else:
            rows += [
                charts.HeroRow("Pooled, same routes", band, reading, pooled=True)
                for band, reading in zip(
                    ("busy", "quiet", "difference"), same, strict=True
                )
            ]
    for scope in results.classes():
        if has_pooled and not results.eligible(scope):
            continue
        rows += [
            charts.HeroRow(
                CLASS_LABELS[scope],
                band,
                results.gap(scope, key),
                descriptive=not results.eligible(scope),
            )
            for band, key in (("busy", "high"), ("quiet", "low"))
        ]
    return rows


def _apart(results: Results) -> str | None:
    """Why some kinds stay outside the pooled estimate, with their gaps."""
    named, reasons = [], []
    for scope in results.classes():
        row = results.gap(scope, "high")
        if row is None or results.eligible(scope):
            continue
        label = CLASS_PROSE[scope]
        named.append(
            f"{label} ({minutes(row['estimate'])}, interval {interval(row)})"
            if known(row)
            else label
        )
        flags = row.get("eligibility") or {}
        departure = results.gap(scope, "high", "departure")
        if scope in results.plan["weather"]["descriptive_classes"]:
            reasons.append(
                f"{label.capitalize()} at an airport moves with the upper winds that "
                "change flight time, so its figure mixes the two."
            )
        elif flags.get("wind") is False and departure and known(departure):
            reasons.append(
                f"{label.capitalize()} failed a check: departing flights, which "
                f"should show almost no gap, show {_with_interval(departure)}."
            )
        elif flags.get("lift") is False:
            reasons.append(
                f"{label.capitalize()} failed a check: official delay statistics do "
                "not single it out."
            )
        elif flags.get("treated_weeks") is False:
            reasons.append(f"{label.capitalize()} covers too few weeks.")
    if not named:
        return None
    listed = join_words(named)
    verb = "are" if len(named) > 1 else "is"
    start = f"{listed[0].upper()}{listed[1:]}"
    return " ".join([f"{start} {verb} reported apart.", *reasons])


def _pooled_reading(results: Results) -> str:
    """What the verdict of the first test lets the pooled estimate say."""
    verdicts = results.data["meta"]["verdicts"]
    plan = results.plan
    held, total = results.holding("P")
    if verdicts["p"] == "negligible":
        return (
            f"The whole interval lies within {plan['p']['negligible_band']:g} minutes "
            "of zero, which the analysis plan calls negligible."
        )
    return {
        None: "",
        "no_eligible_class": "",
        "placebo": f"The rerun with weather from {plan['placebo']['lag_days']} days "
        "later did not pass, so this figure is not read as an effect of weather.",
        "alternatives": f"It held in {held} of {total} alternative definitions, and "
        f"the analysis plan asks for {plan['p']['alternatives_required']}.",
        "negative": "A gap below zero points to something the design leaves "
        "uncontrolled, most likely upper winds, so no cost is claimed.",
        "straddles_threshold": "The interval does not settle whether the gap reaches "
        f"{plan['p']['min_estimate']:g} minutes.",
    }[verdicts["p_reason"]]


def _shown(row: Row | None) -> Data | None:
    """A reading as text, None when it could not be estimated."""
    if row is None or not known(row):
        return None
    return {
        "estimate": minutes(row["estimate"]),
        "interval": interval(row),
        "flights": count(row.get("n_treated")),
        "weeks": count(row.get("treated_weeks")),
        "compared": count(row.get("n_control")),
    }


def _shift(results: Results) -> Data | None:
    """Busy minus quiet months, standardised by kind of weather.

    None when the comparison could not be made. ``reading`` is what the verdict
    of the second test lets the difference say.
    """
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
                    "not used" if row["weight"] is None else percent(row["weight"]),
                ]
            )
    mid = results.gap("l_standardised", "mid")
    return {
        "difference": _shown(difference),
        "high": _shown(high),
        "low": _shown(low),
        "wider": _by_month(results, "L"),
        "split": _split(results, difference),
        "readings": _readings(results),
        "checks": _shift_checks(results),
        "every_route": _every_route(results, low),
        "against": _against(results),
        "mid": _with_interval(mid) if mid is not None and known(mid) else None,
        "reading": _shift_reading(results, difference),
        "together": _joint_reading(results),
        "table": table(
            ["Weather", "Busy minus quiet, min", "Interval", "Weight"],
            rows,
            "Difference in the gap by kind of weather, on routes flown in both "
            "periods. Weight: share of busy-month arrivals in that weather.",
        ),
    }


def _by_month(results: Results, test: str) -> str | None:
    """The interval of a test with calendar months as its independent unit."""
    row = results.variant("cluster_month", test)
    return interval(row) if row is not None and known(row) else None


def _split(results: Results, difference: Row) -> str | None:
    """The busy months before the shock against the later ones, beside the claim."""
    before = results.variant("high_band_before_shock", "P")
    after = results.variant("high_band_after_shock", "P")
    change = results.variant(SPLIT, "L")
    if before is None or after is None or not (known(before) and known(after)):
        return None
    text = (
        f"{ADDED}split at the start of the pandemic, the busy-month gap was "
        f"{_with_interval(before)} before and {_with_interval(after)} after, on every "
        "route."
    )
    if change is None or not known(change):
        return text
    text += (
        " On routes flown in both, the two busy periods differ by "
        f"{_with_interval(change)}"
    )
    share = change["estimate"] / difference["estimate"]
    text += (
        f", about half of the {minutes(difference['estimate'])} between busy and quiet "
        "months."
        if 0.45 <= share <= 0.55
        else f", next to {minutes(difference['estimate'])} between busy and quiet months."
    )
    text += _same_era(results)
    if change["ci_lo"] > 0:
        text += (
            " Part of the busy against quiet difference may therefore be calendar time."
        )
    return text


def _same_era(results: Results) -> str:
    """The difference with the busy months from before the shock left out."""
    row = results.variant(SAME_ERA, "L")
    if row is None or not known(row):
        return ""
    text = (
        " With only the busy months after the start of the pandemic, busy minus quiet "
        f"is {_with_interval(row)}"
    )
    wider = results.variant(f"{SAME_ERA}_cluster_month", "L")
    if wider is not None and known(wider):
        text += f", or {interval(wider)} with calendar months as the unit"
    parts = [
        f"{_with_interval(part)} for {CLASS_PROSE[scope]} alone"
        for scope in results.classes()
        if (part := results.variant(f"{SAME_ERA}_{scope}", "L")) is not None
        and known(part)
    ]
    text += f". It is {join_words(parts)}." if parts else "."
    return text + _late_busy(results)


def _late_busy(results: Results) -> str:
    """When the busy months after the shock fall, which that contrast leaves open."""
    study = {hub["icao"] for hub in results.study}
    shock = results.plan["crossq"]["window"][1]
    years = Counter(
        row["month"][:4]
        for row in results.data["recovery"]["monthly"]
        if row["icao"] in study and row["load_band"] == "high" and row["month"] > shock
    )
    if not years:
        return ""
    year, n = years.most_common(1)[0]
    return (
        f" Of those busy months, counted per airport, {n} of {years.total()} fall in "
        f"{year}. So the two sides still differ in calendar time, and only airports "
        "whose traffic had returned are on the busy side."
    )


def _readings(results: Results) -> str | None:
    """What could leave the pattern of the second test, when it came out as a yes."""
    if results.data["meta"]["verdicts"]["l"] != "yes":
        return None
    return (
        "The data do not show a mechanism. Less queueing at emptier airports would "
        "leave this pattern, and so would other changes of those years."
    )


def _unseparated(results: Results) -> bool:
    """A claim of yes that the added checks cannot tell from the pandemic period.

    True when the contrast without the busy months from before the shock, net of its
    later-weather check, has zero in its interval.
    """
    net = results.variant(SAME_ERA_NET, "L")
    if results.data["meta"]["verdicts"]["l"] != "yes" or net is None or not known(net):
        return False
    return bool(net["ci_lo"] <= 0 <= net["ci_hi"])


def _within_bound(results: Results, row: Row) -> bool:
    """Whether a rerun with later weather stays where the plan wants the busy one."""
    bound = results.plan["placebo"]["bound"]
    return bool(-bound <= row["ci_lo"] and row["ci_hi"] <= bound)


def _caution(results: Results) -> str | None:
    """What weakens the second headline sentence, printed right under it."""
    if results.data["meta"]["verdicts"]["l"] != "yes":
        return None
    parts = []
    apart = _unseparated(results)
    if apart:
        parts.append(
            "Quiet months fall in the pandemic, and added checks cannot separate a "
            "traffic effect from that period."
        )
    low = results.gap("l_standardised", "low", "placebo")
    where = " on the routes flown in both periods"
    if low is None or not known(low):
        low, where = results.gap("pooled", "low", "placebo"), ""
    if low is not None and known(low) and not _within_bound(results, low):
        parts.append(
            f"A rerun with the weather of {results.plan['placebo']['lag_days']} days "
            f"later should read zero, and in quiet months{where} it reads "
            f"{_with_interval(low, CHECK_PLACES)}."
        )
        net = results.variant(SAME_ERA_NET, "L")
        if apart and net is not None:
            parts.append(
                "With that rerun taken off, and only the busy months after the start "
                f"of the pandemic, the difference is {_with_interval(net)}."
            )
    return " ".join(parts) or None


def _joint_reading(results: Results) -> str | None:
    """What the rule and the added checks say as one, beside a claim of yes."""
    if not _unseparated(results):
        return None
    return (
        "Read together: the rule of the analysis plan returns yes, and the added "
        "checks below cannot separate a traffic effect from the pandemic period."
    )


def _shift_checks(results: Results) -> str | None:
    """The rerun with later weather outside busy months, where the export has it."""
    low = results.gap("pooled", "low", "placebo")
    if low is None or not known(low):
        return None
    rule = results.plan["placebo"]
    bound = rule["bound"]
    inside = _within_bound(results, low)
    text = (
        f"{ADDED if is_added(low, fallback=True) else ''}the comparison rerun with the "
        f"weather of {rule['lag_days']} days later should read zero. In quiet months "
        f"it reads {_with_interval(low, CHECK_PLACES)}"
    )
    text += (
        "."
        if inside
        else f". The interval reaches beyond the {MINUS}{bound:g} to {bound:g} the plan "
        "allows in busy months, so the quiet-month figure carries some variation "
        "unrelated to the weather of the hour."
    )
    middle = results.gap("pooled", "mid", "placebo")
    if middle is not None and known(middle):
        text += (
            " In the months in between it reads "
            f"{_with_interval(middle, CHECK_PLACES)}."
        )
    own_low = results.gap("l_standardised", "low", "placebo")
    own = results.gap("l_standardised", "difference", "placebo")
    change = results.gap("pooled", "difference", "placebo")
    if own_low is not None and own is not None and known(own_low) and known(own):
        text += (
            " On the routes and weights of this comparison it reads "
            f"{_with_interval(own_low, CHECK_PLACES)} in quiet months and "
            f"{_with_interval(own, CHECK_PLACES)} as busy minus quiet."
        )
    elif change is not None and known(change):
        text += f" Busy minus quiet, it reads {_with_interval(change, CHECK_PLACES)}."
    net = results.variant(NET, "L")
    if net is not None and known(net):
        text += (
            " Taking the same check off the difference, on its own routes and weights, "
            f"leaves {_with_interval(net)}."
        )
        text += _net_by_kind(results)
    era_net = results.variant(SAME_ERA_NET, "L")
    if era_net is not None and known(era_net):
        text += (
            " With only the busy months after the start of the pandemic, it leaves "
            f"{_with_interval(era_net)}."
        )
    if not inside and results.data["meta"]["verdicts"]["l"] == "yes":
        text += " The rule for this comparison holds no such check."
    return f"{text[0].upper()}{text[1:]}"


def _net_by_kind(results: Results) -> str:
    """The same per kind of weather, and which kinds keep a difference."""
    found = [
        (scope, row)
        for scope in results.classes()
        if (row := results.variant(f"{NET}_{scope}", "L")) is not None and known(row)
    ]
    if not found:
        return ""
    parts = [f"{_with_interval(row)} for {CLASS_PROSE[k]}" for k, row in found]
    kept = [CLASS_PROSE[k] for k, row in found if clears_zero(row)]
    text = f" By kind of weather it leaves {join_words(parts)}"
    if kept and len(kept) < len(found):
        text += f", so what remains rests on {join_words(kept)}"
    return f"{text}."


def _every_route(results: Results, low: Row) -> str | None:
    """The quiet figure of chart 1, when it prints another value than this test."""
    row = results.gap("pooled", "low")
    if row is None or not known(row):
        return None
    if minutes(row["estimate"]) == minutes(low["estimate"]):
        return None
    return _with_interval(row)


def _against(results: Results) -> str | None:
    """Kinds outside the pooled estimate whose gap is larger in quiet months."""
    found = []
    for scope in results.classes():
        high, low = results.gap(scope, "high"), results.gap(scope, "low")
        if results.eligible(scope) or not (known(high) and known(low)):
            continue
        assert high is not None and low is not None
        if low["estimate"] > high["estimate"]:
            found.append(
                f"{CLASS_PROSE[scope]}: {_with_interval(high)} in busy months, "
                f"{_with_interval(low)} in quiet ones"
            )
    return "; ".join(found) or None


def _share_held(held: int, total: int) -> str:
    return f"all {total}" if held == total else f"{held} of {total}"


def _shift_reading(results: Results, difference: Row) -> str:
    rule = results.plan["l"]
    held, total = results.holding("L")
    clear = (
        difference["estimate"] >= rule["min_estimate"]
        and difference["ci_lo"] > rule["interval_above"]
    )
    verdict = results.data["meta"]["verdicts"]["l"]
    if verdict == "yes":
        return (
            f"The gap was smaller in quiet months, and that held in "
            f"{_share_held(held, total)} alternative definitions."
        )
    if verdict == "no":
        return (
            f"The whole interval lies within {rule['no_band']:g} minutes of zero, so "
            "the gap was about the same in both periods."
        )
    if verdict == "inconclusive" and clear:
        return (
            f"It held in {held} of {total} alternative definitions, and the analysis "
            f"plan asks for {rule['alternatives_required']}, so the question stays open."
        )
    if verdict == "inconclusive":
        return "This does not settle whether the gap changed with traffic."
    return ""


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
    kinds = [CLASS_PROSE[k] for k in results.classes() if results.eligible(k)]
    # Ground delay counts days of every kind of weather, over all airports as at
    # each one. The only all-airport figure for the air counts the pooled kinds, so
    # the two never share a row.
    rows = [
        charts.LedgerRow(None, "All, pooled kinds", pooled_air, None, NO_FIGURE),
        charts.LedgerRow(None, "All, four kinds", None, pooled_ground, NO_FIGURE),
    ] + [
        charts.LedgerRow(
            hub["icao"],
            name_of(hub),
            air_day(hub),
            results.ground.get((hub["icao"], "high")),
        )
        for hub in ordered
    ]
    total = len(ordered)
    single = [row for row in rows if row.icao is not None]
    air_up = sum(clears_zero(row.air) for row in single)
    ground_up = sum(clears_zero(row.ground) for row in single)
    title = "Extra minutes per arrival by whole day of bad weather, in the air and on the ground, by airport"

    def cell(row: charts.LedgerRow, reading: Row | None) -> str:
        if reading is None or not known(reading):
            return row.absent
        return minutes(reading["estimate"])

    desc = "; ".join(
        f"{row.label}: air {cell(row, row.air)}, ground {cell(row, row.ground)}"
        for row in rows
    )
    thin = sum(not known(row.air) for row in single)
    noted = any(hub["reason"] for hub in results.hubs)
    body = [
        [
            row.label,
            cell(row, row.air),
            interval(row.air) if row.air is not None else "n/a",
            cell(row, row.ground),
            interval(row.ground) if row.ground is not None else "n/a",
            decimals((row.ground or {}).get("delay_per_arrival_all_days"), 2),
            percent((row.ground or {}).get("share_days_with_delay")),
            *(["n/a"] * (3 if noted else 2)),
        ]
        for row in rows
        if row.icao is None
    ]
    for hub in [*ordered, *(h for h in results.hubs if h["role"] != "study")]:
        ground = results.ground.get((hub["icao"], "high")) or {
            "estimate": None,
            "ci_lo": None,
            "ci_hi": None,
            "delay_per_arrival_all_days": None,
            "share_days_with_delay": None,
        }
        air = air_day(hub)
        body.append(
            [
                name_of(hub) + ("" if hub["role"] == "study" else " (reserve)"),
                measured(air["estimate"]),
                interval(air),
                measured(ground["estimate"]),
                interval(ground),
                decimals(ground["delay_per_arrival_all_days"], 2),
                percent(ground["share_days_with_delay"]),
                measured(hub["penalty_estimate"]),
                minutes(hub["penalty_shrunk"]),
                *([_reason(hub["reason"])] if noted else []),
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
    ranked = [*reversed(shrunk), *(h for h in ordered if h["penalty_shrunk"] is None)]
    listed = ranked if separable else ordered
    spread = [
        charts.SpreadRow(
            hub["icao"],
            name_of(hub),
            {
                "estimate": hub["penalty_estimate"],
                "ci_lo": hub["penalty_ci_lo"],
                "ci_hi": hub["penalty_ci_hi"],
            },
            hub["penalty_shrunk"],
        )
        for hub in listed
    ]
    spread_table = table(
        ["Airport", "Gap, min", "Interval", "Shrunk, min"],
        [
            [
                name_of(hub),
                measured(hub["penalty_estimate"]),
                interval(hub, "penalty_"),
                minutes(hub["penalty_shrunk"]),
            ]
            for hub in listed
        ],
        "Gap in busy months by hour of weather. Shrunk: pulled toward the mean of "
        f"the study airports. A bound printed {MINUS}0.0 lies just below zero.",
    )
    spread_title = "Extra minutes in the air by hour of weather, by airport"
    spread_desc = "; ".join(
        f"{row.label}: {measured(row.gap['estimate'])}, shrunk {minutes(row.shrunk)}"
        for row in spread
    )
    above = sum(clears_zero(row.gap) for row in spread)
    return {
        "chart2": {
            "svg": Markup(charts.ledger(rows, title, desc)),
            "caption": (
                f"The interval lies above zero at {air_up} of {total} airports for "
                f"the air, and at {ground_up} of {total} for the ground."
                + (
                    f" {thin} airport{'s' if thin > 1 else ''} had too few flights "
                    "to measure the air."
                    if thin
                    else ""
                )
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
                    "Air by whole day, min",
                    "Interval",
                    "Ground, min",
                    "Interval",
                    "Delay per arrival, all days",
                    "Days with delay",
                    "Air by hour of weather, min",
                    "By hour, shrunk",
                    *(["Why a figure is missing"] if noted else []),
                ],
                body,
                "Busy months. By whole day: bad-weather days against clear days of the "
                "same month, with days of all four kinds of weather unless the row says "
                "otherwise. Shrunk: pulled toward the mean of the study airports.",
            ),
        },
        "pooled_days": _pooled_days(results, ordered, kinds),
        "chart6": {
            "svg": Markup(charts.spread_chart(spread, spread_title, spread_desc)),
            "caption": f"By hour of weather, the interval lies above zero at {above} of "
            f"{total} airports.",
            "order": "Sorted by the shrunk value."
            if separable
            else f"Sorted by {results.plan['selection']['year']} traffic.",
        },
        "ground": _shown(pooled_ground),
        "ground_quiet": _shown(results.ground.get(("pooled", "low"))),
        "air_day": _shown(pooled_air),
        "air_day_kinds": join_words(kinds).replace(" and ", " or "),
        "spread": {
            "separable": separable,
            "table": spread_table,
            "turned": _turned(ordered),
            "reliability": None if reliability is None else f"{reliability:.2f}",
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


def _pooled_days(results: Results, hubs: list[Row], kinds: list[str]) -> list[Data]:
    """Air and ground per airport on days of the pooled kinds alone, once exported."""
    if "pooled_days" not in results.data["hubs"]:
        return []

    def cells(hub: Row, side: str) -> list[str]:
        key = f"{side}_day_pooled_"
        return [measured(hub[f"{key}estimate"]), interval(hub, key)]

    return [
        table(
            ["Airport", "Air by whole day, min", "Interval", "Ground, min", "Interval"]
            + ["Bad days"],
            [
                [
                    name_of(hub),
                    *cells(hub, "air"),
                    *cells(hub, "ground"),
                    count(hub["n_pooled_days"]),
                ]
                for hub in hubs
            ],
            late("Busy months, the same two gaps on days of ")
            + f"{join_words(kinds).replace(' and ', ' or ')} only, the pooled kinds.",
        )
    ]


def _turned(hubs: list[Row]) -> str | None:
    """Airports whose gap has another sign by whole day than by hour of weather."""
    found = []
    for hub in hubs:
        day, hour = hub["air_day_estimate"], hub["penalty_estimate"]
        if day is None or hour is None or min(abs(day), abs(hour)) < 0.05:
            continue
        if (day > 0) != (hour > 0):
            found.append(
                f"{name_of(hub)} (from {minutes(day)} by whole day to {minutes(hour)} "
                "by hour, both as measured)"
            )
    return join_words(found) or None


def _reason(text: str | None) -> str:
    """The ``reason`` of hubs.json with its two estimates named as in the table."""
    named = (text or "").replace("air_day: ", "air: ")
    return named.replace("penalty: ", "air by hour: ")


def _sentence(air: Row | None, ground: Row | None) -> str:
    """The whole-day half of the picker sentence for one airport."""
    parts = []
    if air is not None and known(air):
        parts.append(f"{minutes(air['estimate'])} minutes in the air")
    if ground is not None and known(ground):
        parts.append(
            f"{minutes(ground['estimate'])} minutes of ground delay per arrival"
        )
    if not parts:
        return "Too few flights to compare bad-weather days with clear days."
    text = f"Busy months, bad weather of any kind, by whole day: {' and '.join(parts)}."
    if air is None or not known(air):
        text += " Too few flights to measure the time in the air."
    if ground is None or not known(ground):
        text += " Too few days to measure the ground delay."
    return text


def _together(air: Row | None, ground: Row | None) -> str:
    """The same for all airports, where each figure counts its own kinds of day."""
    text = ""
    if ground is not None and known(ground):
        text += (
            " Busy months, bad weather of any kind, by whole day: "
            f"{minutes(ground['estimate'])} "
            "minutes of ground delay per arrival."
        )
    if air is not None and known(air):
        text += (
            f" Time in the air: {minutes(air['estimate'])} minutes, on busy-month days of the "
            "pooled kinds only, so it is no average of the airports below."
        )
    return text or " Too few flights to compare bad-weather days with clear days."


def _levels(name: str, official: str, raw: str, year: int, baseline: int) -> str:
    """The recovery half of the picker sentence. A missing count is named."""
    if official == "n/a":
        text = f"{name}: no official level for {year}"
    else:
        text = f"{name}: {official} of {baseline} traffic in {year} by official counts"
    return f"{text}, {'no level' if raw == 'n/a' else raw} by a raw count of tracked aircraft."


def _picker(results: Results, air: Row | None, ground: Row | None) -> Data:
    year = results.plan["r"]["annual_year"]
    baseline = results.plan["baseline"]["year"]
    airports = {}
    for hub in sorted(results.study, key=lambda hub: str(hub["city"])):
        icao = hub["icao"]
        official = percent(results.summary[icao]["ratio_2022"])
        raw = percent(hub["ratio_opensky_raw_2022"])
        own_air, own_ground = air_day(hub), results.ground.get((icao, "high"))
        airports[icao] = {
            "name": name_of(hub),
            "text": f"{_levels(name_of(hub), official, raw, year, baseline)} "
            + _sentence(own_air, own_ground),
        }
    levels = [
        level
        for hub in results.study
        if (level := results.summary[hub["icao"]]["ratio_2022"]) is not None
    ]
    raws = [
        hub["ratio_opensky_raw_2022"]
        for hub in results.study
        if hub["ratio_opensky_raw_2022"] is not None
    ]

    def span(values: list[float]) -> str:
        return f"{percent(min(values))} to {percent(max(values))}" if values else "n/a"

    every = {
        "name": f"All {len(results.study)} airports",
        "text": _levels(
            f"The {len(results.study)} airports together",
            span(levels),
            span(raws),
            year,
            baseline,
        )
        + _together(air, ground),
    }
    return {"all": every, "airports": airports}


# --- recovery ----------------------------------------------------------------


def _recovery(results: Results) -> Data:
    start = f"{results.plan['selection']['year'] + 1}-01"
    official: dict[str, dict[str, float | None]] = defaultdict(dict)
    raw: dict[str, dict[str, float | None]] = defaultdict(dict)
    for row in results.data["recovery"]["monthly"]:
        official[row["icao"]][row["month"]] = row["ratio"]
    for row in results.data["capture"]:
        raw[row["icao"]][row["month"]] = row["ratio_opensky_raw"]
    months = sorted({m for by in official.values() for m in by if m >= start})

    def level_of(hub: Row) -> float | None:
        level: float | None = results.summary[hub["icao"]]["ratio_2022"]
        return level

    # Highest level first, an airport without one last.
    study = sorted(
        results.study, key=lambda h: (level_of(h) is None, -(level_of(h) or 0))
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
        lowest = (
            f"Lowest month {percent(panel.trough)} in {month_name(panel.trough_month)}. "
            if panel.trough is not None
            else ""
        )
        desc = f"{lowest}Official level {percent(panel.level_2022)}, raw track count {percent(level)}."
        svg = charts.recovery_panel(panel, top, f"c3-{hub['icao']}", desc)
        drawn.append({"icao": hub["icao"], "svg": Markup(svg)})
        if level is not None and panel.level_2022 is not None:
            gaps.append((level - panel.level_2022, hub, level, panel.level_2022))
    # Under one point the two counts print the same percentage.
    over = [entry for entry in gaps if entry[0] >= 0.01]
    widest = max(gaps, key=lambda entry: entry[0]) if gaps else None
    year = results.plan["r"]["annual_year"]
    baseline = results.plan["baseline"]["year"]
    caption = (
        f"Raw track counts overstate the {year} level by one point or more at "
        f"{len(over)} of {len(study)} airports"
    )
    caption += f", most of all at {name_of(widest[1])}." if widest and over else "."
    summary = table(
        ["Airport", f"Official level {year}, % of {baseline}"]
        + [f"Raw track count {year}, % of {baseline}", "Lowest", "In"]
        + [f"Back at {percent(results.plan['r']['recovered_ratio'])}"],
        [
            [
                name_of(hub),
                percent(results.summary[hub["icao"]]["ratio_2022"]),
                percent(hub["ratio_opensky_raw_2022"]),
                percent(results.summary[hub["icao"]]["trough_ratio"]),
                month_name(results.summary[hub["icao"]]["trough_month"])
                if results.summary[hub["icao"]]["trough_month"]
                else "n/a",
                month_name(results.summary[hub["icao"]]["first_month_80"]),
            ]
            for hub in study
        ],
        "Counts against the baseline year. Back: first month, counting from the lowest "
        "one, in which that month and the two before it together reach that level.",
    )
    # Twenty columns do not read as a table, so the months are a file.
    lines = ["month,airport,official_share_of_baseline,raw_tracks_share_of_baseline"]
    for month in months:
        for hub in study:
            pair = (official[hub["icao"]].get(month), raw[hub["icao"]].get(month))
            cells = ["" if value is None else f"{value:.4f}" for value in pair]
            lines.append(",".join([month, hub["iata"], *cells]))
    ranked = [hub for hub in study if level_of(hub) is not None]
    return {
        "chart3": {"panels": drawn, "caption": caption, "tables": [summary]},
        "monthly_csv": "\n".join(lines) + "\n",
        "recovery": {
            "year": year,
            "over": len(over),
            "total": len(study),
            "low": f"{percent(level_of(ranked[-1]))} ({name_of(ranked[-1])})"
            if ranked
            else None,
            "high": f"{percent(level_of(ranked[0]))} ({name_of(ranked[0])})"
            if ranked
            else None,
            "widest": {
                "airport": name_of(widest[1]),
                "raw": percent(widest[2]),
                "official": percent(widest[3]),
            }
            if widest and over
            else None,
        },
    }


# --- the first question ------------------------------------------------------


def _question(results: Results) -> Data:
    source = results.data["original_question"]
    hubs = {hub["icao"]: hub for hub in results.hubs}
    margin = NormalDist().inv_cdf(0.5 + results.plan["inference"]["level"] / 2)
    cities = Counter(hub["city"] for hub in results.study)

    def short(hub: Row) -> str:
        """The city, with the airport code where two airports share it."""
        return name_of(hub) if cities[hub["city"]] > 1 else str(hub["city"])

    first, last = results.plan["crossq"]["window"]
    window = f"{first[:4]} to {month_name(last)}"
    points = [
        charts.QuestionPoint(
            row["icao"],
            short(hubs[row["icao"]]),
            hubs[row["icao"]]["iata"],
            row["x"],
            row["x"] - margin * row["x_se"],
            row["x"] + margin * row["x_se"],
            row["y"],
        )
        for row in source["points"]
        if row["x"] is not None
        and row["x_se"] is not None
        and row["y"] is not None
        and hubs[row["icao"]]["role"] == "study"
    ]
    main = _main_row(results.data)
    r = _signed(main["r"])
    span = _span(main["ci95_lo"], main["ci95_hi"])
    answer, reading = _question_reading(main, results.plan)
    title = (
        f"Extra minutes in bad weather, {window} only, against official traffic later"
    )
    if main["r"] is None:
        desc = f"{len(points)} airports, too few for a correlation."
        caption = (
            f"Across {main['n_airports']} airports there is no correlation to report."
        )
    else:
        desc = f"Correlation {r}, interval {span}, {main['n_airports']} airports."
        caption = (
            f"Across {main['n_airports']} airports the correlation is {r} "
            f"({results.level}% interval {span}): {reading}."
        )
        if main["verdict"] != "not_assessable":
            reported = results.plan["crossq"]["reported"]
            others = [row for row in source["stats"] if row["variant"] in reported]
            same = sum(_same_reading(row, main) for row in others)
            caption += (
                f" {same} of {len(others)} other versions in the plan read the same."
            )
    planned = {"unshrunk", *results.plan["crossq"]["reported"]}

    def version(row: Row) -> str:
        name = QUESTION_LABELS[row["variant"]]
        added = is_added(row, fallback=row["variant"] not in planned)
        return late(name) if added else name

    def verdict(row: Row) -> str:
        opposite = row["verdict"] == "yes" and row["r"] < 0
        return VERDICT_LABELS[row["verdict"]] + (
            ", in the opposite direction" if opposite else ""
        )

    point_table = table(
        ["Airport", f"Gap, {window} only, min", "Arrivals", "Official level"],
        [
            [
                name_of(hubs[row["icao"]]),
                measured(None if row["x"] is None else -row["x"]),
                count(row["n_treated"]),
                percent(row["y"]),
            ]
            for row in sorted(
                source["points"], key=lambda point: name_of(hubs[point["icao"]])
            )
        ],
        "Points of the chart, with the reserve airports.",
    )
    stat_table = table(
        ["Version", "Airports", "r", "Interval", "Rank correlation"]
        + ["Leaving one out", "Reliability", "Reading"],
        [
            [
                version(row),
                count(row["n_airports"]),
                _signed(row["r"]),
                _span(row["ci95_lo"], row["ci95_hi"]),
                _signed(row["spearman"]),
                _span(row["loo_min"], row["loo_max"]),
                _signed(row["reliability"]),
                verdict(row),
            ]
            for row in source["stats"]
        ],
        "r: the correlation, on gaps with the sign turned so that a higher value means "
        "bad weather absorbed better. Rank correlation: the same on the order of the "
        "airports. Leaving one out: the range of r when each airport is dropped in turn.",
    )
    return {
        "chart4": {
            "svg": Markup(
                charts.question_chart(
                    points,
                    title,
                    desc,
                    window=window,
                    fitted=main["verdict"] == "yes" and len(points) > 2,
                )
            ),
            "fitted": main["verdict"] == "yes" and len(points) > 2,
            "window": window,
            "caption": caption,
            "tables": [point_table, stat_table],
        },
        "question": {
            "answer": answer,
            "n": main["n_airports"],
            "limit": _question_limit(results, main),
        },
    }


def _main_row(data: Data) -> Row:
    """The row of the first question that decides."""
    row: Row = next(
        row
        for row in data["original_question"]["stats"]
        if row["variant"] == "unshrunk"
    )
    return row


def _same_reading(row: Row, main: Row) -> bool:
    """Same verdict, and for a relation also the same direction."""
    if row["verdict"] != main["verdict"]:
        return False
    return main["verdict"] != "yes" or bool((row["r"] > 0) == (main["r"] > 0))


def _question_reading(main: Row, plan: Data) -> tuple[str, str]:
    """The answer as a sentence, and the end of the caption under the chart."""
    rule, year = plan["crossq"], plan["r"]["annual_year"]
    n, verdict, reliability = main["n_airports"], main["verdict"], main["reliability"]
    if verdict == "yes":
        near = min(abs(main["ci95_lo"]), abs(main["ci95_hi"]))
        thin = " The interval barely clears zero." if near < THIN_R else ""
        place = "higher" if main["r"] > 0 else "lower"
        start = "yes" if main["r"] > 0 else "the correlation points the other way"
        return (
            f"Across {n} airports, {start}: those with a smaller gap stood {place} in "
            f"{year}.{thin} This is an association.",
            f"airports with a smaller gap stood {place} in {year}",
        )
    if verdict == "no":
        return (
            f"Across {n} airports, no: any relation between the two is weak.",
            f"at most a weak relation, inside {MINUS}{rule['no_band']:g} to "
            f"{rule['no_band']:g} at the {rule['no_level'] * 100:.0f}% level",
        )
    if verdict == "inconclusive":
        return (
            f"The {n} airports with enough flights do not settle it.",
            "the direction stays open",
        )
    # Not assessable, for one of two registered reasons.
    if n < rule["min_airports"]:
        return (
            f"This data cannot say: {n} airports have enough flights, and the "
            f"analysis plan asks for {rule['min_airports']} before reading an answer.",
            "too few airports to read it",
        )
    share = "" if reliability is None else f" (reliability {reliability:.2f})"
    return (
        "This data cannot say: the gaps of the airports differ by little more than "
        f"sampling noise{share}, and the analysis plan asks for a reliability of "
        f"{rule['reliability']:g}.",
        "too much noise in the gaps to read it",
    )


def _question_limit(results: Results, main: Row) -> str:
    """For a claimed relation what weakens the claim, else what hides a relation."""
    rule, n = results.plan["crossq"], main["n_airports"]
    if main["verdict"] == "yes":
        chance = percent(power(rule["no_band"], n, rule["yes_level"]))
        return (
            f"the interval treats the {n} airports as independent, although airports "
            f"of one country shared travel rules. A test on {n} airports has a "
            f"{chance} chance of detecting a true correlation of {rule['no_band']}, "
            "and when a test that weak clears zero, it tends to overstate the size."
        )
    needed = airports_needed(rule["no_band"], 0.8, rule["yes_level"])
    return (
        f"{n} airports are few. A study would need about {needed} to detect a weak "
        f"correlation, {rule['no_band']}, in four tries out of five."
    )


def _span(lo: float | None, hi: float | None) -> str:
    if lo is None or hi is None:
        return "n/a"
    return f"{_signed(lo)} to {_signed(hi)}"


def _signed(value: float | None) -> str:
    if value is None:
        return "n/a"
    text = f"{abs(value):.2f}"
    return f"{MINUS}{text}" if value < 0 and text != "0.00" else text


# --- sensitivity -------------------------------------------------------------


def _forest(results: Results) -> Data:
    counts = results.data["meta"]["counts"]
    n_study, n_all = counts["n_study"], counts["n_study"] + counts["n_reserve"]
    plan = results.plan
    dropped = next(
        spec["drop_top_date_share"]
        for spec in plan["reported_specs"]
        if "drop_top_date_share" in spec
    )

    def label_of(row: Row) -> str:
        scheme = plan["weather"].get(row["variant"], plan["weather"]["primary"])
        text = VERSION_LABELS.get(row["variant"]) or str(row["label"]).replace(
            "bootstrap draws", "resamples of whole weeks (bootstrap)"
        )
        if is_added(row) and not text.startswith(ADDED):
            text = late(text)
        return text.format(
            visibility=count(scheme["low_visibility_below_m"]),
            top_dates=percent(dropped),
            n_study=n_study,
            n_all=n_all,
        )

    rows = [{**row, "label": label_of(row)} for row in results.data["sensitivity"]]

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
            if row["test"] == test and row["variant"] != SPLIT
        ]

    def group(title: str, test: str, threshold: float, unit: str) -> charts.ForestGroup:
        """A test, or only its heading when no version of it could be estimated."""
        found = entries(test)
        if all(row.estimate is None for row in found):
            return charts.ForestGroup(f"{title}: no version could be estimated", [])
        return charts.ForestGroup(title, found, threshold, unit=unit)

    split = [
        _check(row["label"], False, row, False)
        for row in rows
        if row["variant"] == SPLIT
    ]
    checks = []
    placebo = results.gap("pooled", "high", "placebo")
    if placebo is not None:
        label = f"Weather of {plan['placebo']['lag_days']} days later (placebo)"
        bound = plan["placebo"]["bound"]
        fails = known(placebo) and not (
            -bound <= placebo["ci_lo"] and placebo["ci_hi"] <= bound
        )
        checks.append(_check(label, True, placebo, fails))
    for scope in results.classes():
        departure = results.gap(scope, "high", "departure")
        if departure is not None:
            label = f"Departures, {CLASS_LABELS[scope].lower()}"
            candidate = scope in plan["weather"]["candidate_classes"]
            fails = (
                known(departure)
                and abs(departure["estimate"]) >= plan["eligibility"]["wind_check"]
            )
            checks.append(_check(label, candidate, departure, fails))
    groups = [
        group(
            "Busy months", "P", plan["p"]["min_estimate"], "extra minutes in the air"
        ),
        group(
            "Busy months minus quiet months",
            "L",
            plan["l"]["min_estimate"],
            "minutes of difference",
        ),
        *(
            [
                charts.ForestGroup(
                    "Busy months before the pandemic minus later busy months",
                    split,
                    unit="minutes of difference",
                )
            ]
            if split
            else []
        ),
        charts.ForestGroup(
            "Checks that should sit near zero",
            checks,
            plan["eligibility"]["wind_check"],
            both_sides=True,
            places=CHECK_PLACES,
        ),
    ]
    title = "Every version of the two tests, with the checks"
    desc = "; ".join(
        f"{part.title}, {row.label}: "
        + (
            "not estimable"
            if row.estimate is None
            else minutes(row.estimate, places=part.places)
        )
        for part in groups
        for row in part.rows
    )

    def tested(row: Row) -> str:
        if row["variant"] == SPLIT:
            return "Busy, before minus after"
        return "Busy" if row["test"] == "P" else "Busy minus quiet"

    def spread(row: Row) -> str:
        span = interval(row)
        ranged = row["variant"] == "leave_one_out" and span != "n/a"
        return f"range {span}" if ranged else span

    def clusters(row: Row) -> str:
        n = count(row["treated_weeks"])
        unit = CLUSTER_UNITS.get(row["variant"])
        return f"{n} {unit}" if unit and n != "n/a" else n

    detail = table(
        ["Test", "Version", "In the rule", "Estimate, min", "Interval", "Arrivals"]
        + ["Weeks or clusters", "Holds"],
        [
            [
                tested(row),
                row["label"],
                "yes" if row["role"] == "decision" else "no",
                "not estimable"
                if row["estimate"] is None
                else minutes(row["estimate"]),
                spread(row),
                count(row["n_treated"]),
                clusters(row),
                "n/a" if is_added(row) else "yes" if row["holds"] else "no",
            ]
            for row in rows
        ],
        "Every version computed. In the rule: the analysis plan counts the version "
        "toward the answer. Holds is left out for checks added after the first results.",
    )
    return {
        "chart5": {
            "svg": Markup(charts.forest(groups, title, desc)),
            "caption": _forest_caption(results),
            "placebo": _placebo(results),
            "table": detail,
            "threshold": f"{plan['p']['min_estimate']:g}",
            "check_bound": f"{plan['eligibility']['wind_check']:g}",
        },
        "narrow_pass": _narrow_pass(results),
    }


def _narrow_pass(results: Results) -> Data | None:
    """A pooled kind that passed the departures check by a hair, and what is left
    of both tests without it."""
    limit = results.plan["eligibility"]["wind_check"]
    inside = [k for k in results.classes() if results.eligible(k)]
    close = [
        (scope, row)
        for scope in inside
        if (row := results.gap(scope, "high", "departure")) is not None
        and known(row)
        and limit - NARROW_MARGIN < abs(row["estimate"]) < limit
    ]
    if len(close) != 1:
        return None
    scope, row = close[0]
    text = (
        f"{CLASS_LABELS[scope]} passes narrowly: departing flights show "
        f"{minutes(row['estimate'], places=CHECK_PLACES)}, just under the limit of "
        f"{limit:g}"
    )
    crosses = row["ci_lo"] < -limit or row["ci_hi"] > limit
    text += ", and the interval crosses it." if crosses else "."
    others = [k for k in inside if k != scope]
    rest = results.gap(others[0], "high") if len(others) == 1 else None
    if rest is not None and known(rest):
        floor = results.plan["p"]["min_estimate"]
        text += (
            f" Without it the busy-month figure would hold {CLASS_PROSE[others[0]]} "
            f"alone: {minutes(rest['estimate'])} minutes ({results.level}% interval "
            f"{interval(rest)})"
        )
        text += (
            f", still above the {floor:g} set as the smallest gap of interest."
            if rest["ci_lo"] > floor
            else "."
        )
        change = results.gap(f"l_class:{others[0]}", "difference")
        if results.same_routes() is not None and change is not None and known(change):
            text += (
                f" Its busy-minus-quiet difference is {minutes(change['estimate'])} "
                f"({interval(change)}), and the analysis plan asks for at least "
                f"{results.plan['l']['min_classes']} kinds before reading that test."
            )
    quiet = results.gap(scope, "low", "departure")
    if quiet is not None and known(quiet):
        text += (
            f" In quiet months, where the check has no part in the rule, departures in "
            f"{CLASS_PROSE[scope]} show {_with_interval(quiet, CHECK_PLACES)}."
        )
    return {"kind": CLASS_LABELS[scope], "text": text}


def _forest_caption(results: Results) -> str:
    primary = results.plan["primary"]["id"]
    held, total = results.holding("P")
    if not known(results.variant(primary, "P")):
        first = "No pooled gap exists to compare with other definitions"
    else:
        first = f"The busy-month gap held in {_share_held(held, total)} alternatives"
    both = held == total
    held, total = results.holding("L")
    if results.data["meta"]["verdicts"]["l"] == "not_read":
        return f"{first}. The second test is not read, because the first did not pass."
    if not known(results.variant(primary, "L")):
        return f"{first}. The busy-minus-quiet difference could not be estimated."
    if both and held == total and known(results.variant(primary, "P")):
        return f"{first}, and so did the busy-minus-quiet difference."
    return f"{first}, and the busy-minus-quiet difference in {held} of {total}."


def _placebo(results: Results) -> str | None:
    """The placebo in words: its reading, and whether it stays in its bound."""
    row = results.gap("pooled", "high", "placebo")
    if row is None or not known(row):
        return None
    rule = results.plan["placebo"]
    bound = rule["bound"]
    inside = -bound <= row["ci_lo"] and row["ci_hi"] <= bound
    return (
        f"Placebo check: rerun with the weather of {rule['lag_days']} days later, "
        f"the gap is {minutes(row['estimate'])} minutes ({results.level}% interval "
        f"{interval(row)}). The interval "
        f"{'stays inside' if inside else 'leaves'} the {MINUS}{bound:g} to {bound:g} "
        "allowed for this check."
        + (
            f" It fails all the same, because the gap has to exceed it by "
            f"{rule['min_margin']:g} minutes or more."
            if inside and results.data["meta"]["verdicts"]["p_reason"] == "placebo"
            else ""
        )
        + " This would show a pattern that comes back at the same hour a week later. It "
        "cannot show anything that travels with the weather, such as upper winds."
    )


def _check(label: str, decides: bool, row: Row, fails: bool) -> charts.ForestRow:
    ends = (row["estimate"], row["ci_lo"], row["ci_hi"])
    return charts.ForestRow(label, decides, *ends, fails=fails)


# --- method and receipts -----------------------------------------------------


def _method(results: Results) -> Data:
    data = results.data
    hubs = {hub["icao"]: hub for hub in results.hubs}

    def passed(flag: bool | None, value: str) -> str:
        if flag is None:
            return "n/a"
        return f"{'pass' if flag else 'fail'} ({value})"

    by_design = results.plan["weather"]["descriptive_classes"]
    kinds = data["validation"]["classes"]
    eligibility = []
    for row in kinds:
        gap = results.gap(row["class"], "high") or {}
        flags = gap.get("eligibility") or {}
        departure = results.gap(row["class"], "high", "departure") or {}
        own_gap = decimals(departure.get("estimate"), 2).replace("-", MINUS)
        eligibility.append(
            [
                CLASS_LABELS.get(row["class"], row["class"]),
                "yes"
                if gap.get("eligible")
                else "no, by design"
                if row["class"] in by_design
                else "no",
                passed(flags.get("lift"), decimals(row["lift"], 1)),
                passed(flags.get("treated_weeks"), count(gap.get("treated_weeks"))),
                passed(flags.get("wind"), own_gap),
                decimals(row["delay_per_arrival_adverse"], 2),
                count(row["weather_days"]),
            ]
        )
    # Clear and marginal days are the same days whatever the kind of weather.
    delays = {
        (row["delay_per_arrival_benign"], row["delay_per_arrival_marginal"])
        for row in kinds
    }
    clear, marginal = next(iter(delays)) if len(delays) == 1 else (None, None)
    scope = join_words(results.plan["selection"]["scope"])
    selection = [
        [
            str(rank),
            name_of(row),
            row["country"],
            count(row["movements_2019"]),
            "yes" if row["in_scope"] else "no",
            "yes" if row["passes_continuity"] else "no",
            row["role"],
            SELECTION_REASONS[row["reason"]].format(scope=scope),
        ]
        for rank, row in enumerate(data["selection"], 1)
    ]
    out = [
        f"{name_of(hubs[row['icao']])} {row['year']} ({percent(row['unknown_share'])})"
        for row in data["validation"]["coverage"]
        if not row["in_weather_analysis"] and row["icao"] in hubs
    ]
    year = results.plan["selection"]["year"]
    return {
        "eligibility": table(
            ["Kind", "Pooled", "Delay check", "Weeks check", "Departures check"]
            + ["Delay on bad days, min", "Bad days"],
            eligibility,
            "Delay check: share of weather-coded delay over share of arrivals on those "
            f"days, {results.plan['eligibility']['lift']:g} or more to pass, with delay that rises from clear to bad days. Weeks "
            f"check: weeks with such arrivals, {results.plan['eligibility']['treated_weeks']}"
            " or more. Departures check: gap of departing flights in busy months, under "
            f"{results.plan['eligibility']['wind_check']:g} minutes.",
        ),
        "day_delay": None
        if clear is None or marginal is None
        else {"clear_day": decimals(clear, 2), "marginal_day": decimals(marginal, 2)},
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
        "by_design": join_words(
            [CLASS_LABELS[k] for k in results.plan["weather"]["descriptive_classes"]]
        ),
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
    single, single_table = _funnel_by_year(results, limit)
    main = table(
        ["Step", *(f"Arrivals, {name}" for name in groups.values())],
        rows,
        "Arrivals left after each filter, all study airports and years.",
    )
    return {
        "tables": [main, *([single_table] if single_table else [])],
        "single": single,
        "points": f"{abs(points):.1f}",
        "step": STEP_LABELS[widest].lower(),
        "direction": "fewer" if points < 0 else "more",
        "stated": abs(points) > limit,
        "limit": limit,
    }


def _funnel_by_year(results: Results, limit: float) -> tuple[str | None, Data | None]:
    """Airports and years where bad-weather arrivals are kept at another rate."""
    kept: dict[tuple[str, int], dict[tuple[str, str], int]] = defaultdict(
        lambda: defaultdict(int)
    )
    study = {hub["icao"]: hub for hub in results.study}
    for row in results.data["funnel"]:
        if row["icao"] in study:
            kept[row["icao"], row["year"]][row["step"], row["group"]] += row["n"]
    first = next(iter(STEP_LABELS))
    found = []
    for (icao, year), n in sorted(kept.items()):
        if not (n[first, "adverse"] and n[first, "benign"]):
            continue
        gaps = {
            step: 100
            * (
                n[step, "adverse"] / n[first, "adverse"]
                - n[step, "benign"] / n[first, "benign"]
            )
            for step in STEP_LABELS
        }
        step = max(gaps, key=lambda s: abs(gaps[s]))
        if abs(gaps[step]) > limit:
            found.append((gaps[step], name_of(study[icao]), year, step, n))
    if not found:
        return None, None
    found.sort(key=lambda entry: -abs(entry[0]))
    points, name, year, _, _ = found[0]
    fewer = sum(entry[0] < 0 for entry in found)
    text = (
        f"One airport and year at a time, {len(found)} of {len(kept)} differ by more "
        f"than {limit:g} points at some step. Bad-weather arrivals are kept less often "
        f"in {fewer} of them and more often in {len(found) - fewer}. The widest is "
        f"{name} in {year}: {abs(points):.1f} points {'fewer' if points < 0 else 'more'}."
    )
    rows = [
        [
            name,
            str(year),
            minutes(points),
            STEP_LABELS[step],
            count(n[first, "adverse"]),
            count(n[first, "benign"]),
        ]
        for points, name, year, step, n in found
    ]
    head = ["Airport", "Year", "Points", "Widest after the step"]
    return text, table(
        [*head, "Arrivals, bad weather", "Arrivals, clear weather"],
        rows,
        f"Airports and years where the share of arrivals kept differs by more than "
        f"{limit:g} points. Points: bad weather minus clear weather.",
    )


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
        "data_steps": dbt.get("pass"),
        "failed": dbt.get("error"),
        "warned": dbt.get("warn"),
        "code_tests": (run.get("pytest") or {}).get("passed"),
        "defects": len(caught) or None,
        "caught": sum(bool(row["caught"]) for row in caught),
        "duration": _duration(sum(stages.values())) if stages else None,
        "machine": run.get("machine"),
        "stages": table(
            ["Stage", "Minutes"],
            [
                [stage.replace("_", " "), f"{value:.1f}"]
                for stage, value in stages.items()
            ],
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


def _duration(total: float) -> str:
    if total < 1:
        return "under a minute"
    return f"about {total:.0f} minute{'' if round(total) == 1 else 's'}"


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
    # The headline compares busy and quiet months on routes flown in both, so the
    # pooled pair uses them too and its difference can be checked by subtraction.
    basis = "pooled" if results.same_routes() is None else "l_standardised"
    baseline = plan["baseline"]["year"]
    n_study = data["meta"]["counts"]["n_study"]
    airports = (
        f"the {n_study} busiest airports in {_scope(plan)}"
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
                f"{percent(plan['load']['high'])} of its {baseline} traffic",
            },
            "quiet": {
                "label": "Quiet months",
                "definition": "when the airport handled under "
                f"{percent(plan['load']['low'])} of its {baseline} traffic",
                "limit": f"Quiet months are mostly {quiet}, so they also differ in "
                "fleet and carrier mix."
                if (quiet := _calendar(results)["quiet"])
                else "The quiet months also differ in fleet and carrier mix.",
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
            "note": None
            if basis == "pooled"
            else "This pair counts only the routes flown in both periods. The first "
            "figure of the headline counts every route.",
            "busy": reading(basis, "high"),
            "quiet": reading(basis, "low"),
            "difference": {
                **{key: difference[key] for key in ("estimate", "ci_lo", "ci_hi")},
                "verdict": data["meta"]["verdicts"]["l"],
            }
            if difference is not None
            and known(difference)
            and data["meta"]["verdicts"]["l"] != "not_read"
            else None,
        },
        "limits": [
            "Cancelled, diverted and ground-held flights are invisible in tracked time.",
            "Upper winds and weather at the origin are only partly controlled.",
        ],
    }
