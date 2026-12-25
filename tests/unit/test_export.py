"""The export: publication rule, file rows and registered sentences, on hand-made results."""

from __future__ import annotations

import json
import string
from typing import Any

import pytest

from headwind import export
from headwind.analysis import official

PREREG = official.load_prereg()
MINIMUM = PREREG["inference"]["min_flights_published"]


def block(estimate: float | None = 1.23456, **changes: Any) -> dict[str, Any]:
    """An analysis block as ``flights.block`` writes it."""
    row: dict[str, Any] = {
        "estimate": estimate,
        "se": 0.1,
        "ci_lo": None if estimate is None else estimate - 0.25,
        "ci_hi": None if estimate is None else estimate + 0.25,
        "ci_method": "analytic",
        "df": 40,
        "n_treated": 400.0,
        "n_control": 2000.0,
        "n_cells": 120,
        "treated_weeks": 41,
        "weeks": 90,
        "estimable": estimate is not None,
        "publishable": True,
        "reason": None if estimate is not None else "no_contributing_cell",
    }
    row.update(changes)
    return row


def results(**changes: Any) -> dict[str, Any]:
    """A small analysis result: one eligible class, two airports."""
    flags = {"lift": True, "treated_weeks": True, "wind": True}
    out: dict[str, Any] = {
        "eligibility": {
            "low_visibility": {"eligible": True, "passes": flags},
            "snow_ice": {
                "eligible": False,
                "passes": {**flags, "treated_weeks": False},
            },
        },
        "eligible_classes": ["low_visibility"],
        "p": block(3.0, ci_method="bootstrap", ci_lo=2.4, ci_hi=3.7),
        "placebo": block(0.05),
        "placebo_bands": {
            "mid": block(-0.3),
            "low": block(-0.4, n_treated=900.0, n_control=5000.0),
            "difference": block(0.45),
        },
        "placebo_benign_only": {"high": block(-0.05), "low": block(-0.35)},
        "placebo_periods": {
            "placebo_before_shock": block(-0.02),
            "placebo_after_shock": block(0.07),
        },
        "placebo_l": {
            "high": block(0.1),
            "mid": block(-0.4),
            "low": block(-0.5),
            "difference": block(0.6),
        },
        "gaps": [
            {"scope": "pooled", "band": "high", "role": "arrival", **block(3.0)},
            {"scope": "pooled", "band": "low", "role": "arrival", **block(1.0)},
            {
                "scope": "low_visibility",
                "band": "high",
                "role": "arrival",
                **block(3.5),
            },
            {
                "scope": "snow_ice",
                "band": "high",
                "role": "arrival",
                **block(4.0, n_treated=19.0, publishable=False),
            },
        ],
        "airports": [
            {
                "icao": "AAAA",
                "role": "study",
                "n_arrivals": 9000,
                "penalty": block(2.5),
                "penalty_shrunk": 2.7,
                "penalty_standardised": block(2.2, min_class_treated=80.0),
                "air_day": block(0.9),
                "air_day_pooled": block(0.8),
                "ground_day_pooled": {
                    "estimate": 5.0,
                    "ci_lo": 4.0,
                    "ci_hi": 6.0,
                    "n_adverse_days": 31,
                },
            },
            {
                "icao": "BBBB",
                "role": "reserve",
                "n_arrivals": 700,
                "penalty": block(5.0, n_treated=12.0, publishable=False),
                "penalty_shrunk": 4.0,
                # Enough flights in all, too few in one class: the flag decides.
                "penalty_standardised": block(
                    4.4, publishable=False, min_class_treated=7.0
                ),
                "air_day": block(None),
                "air_day_pooled": block(None),
                "ground_day_pooled": None,
            },
        ],
        "l": {
            "assessable": True,
            "high": block(3.2),
            "mid": block(2.0),
            "low": block(1.1),
            "difference": block(2.1, ci_method="bootstrap"),
            "class_rows": [
                {
                    "class": "low_visibility",
                    "weight": 0.76543,
                    "high": block(3.4),
                    "mid": block(2.2),
                    "low": block(0.9),
                    "difference": block(2.5),
                }
            ],
        },
        "capture": {
            "airports": [
                {
                    "icao": "AAAA",
                    "capture_2019": 0.7,
                    "capture_2022": 0.9,
                    "ratio_opensky_raw_2022": 1.2,
                },
                {
                    "icao": "BBBB",
                    "capture_2019": 0.6,
                    "capture_2022": 0.9,
                    "ratio_opensky_raw_2022": 1.4,
                },
            ]
        },
        "h": {
            "reliability": float("nan"),
            "standardised": {
                "weights": {"low_visibility": 0.76543, "thunderstorm": 0.23457},
                "n_airports": 1,
                "reliability": 0.61234,
                "rank_correlation": float("nan"),
            },
        },
        "variants": [
            variant("primary", "P", "decision", block(3.0)),
            variant("lenient", "P", "decision", block(2.0)),
            variant("strict", "P", "decision", block(0.1), holds=False),
            variant("primary", "L", "decision", block(2.1)),
            variant("top25", "P", "reported", block(2.9)),
            leave_one_out("P", [(2.8, 300.0, True), (3.3, 350.0, True)]),
            {
                **variant("cluster_month", "P", "reported", block(3.0)),
                "registered": False,
            },
        ],
    }
    out.update(changes)
    return out


def variant(
    name: str, test: str, role: str, body: dict[str, Any], holds: bool = True
) -> dict[str, Any]:
    return {
        "variant": name,
        "label": name,
        "role": role,
        "test": test,
        **body,
        "holds": holds,
    }


def leave_one_out(test: str, runs: list[tuple[float, float, bool]]) -> dict[str, Any]:
    return {
        "variant": "leave_one_out",
        "label": "Leave one airport out",
        "role": "reported",
        "test": test,
        "estimate": None,
        "range_lo": min(value for value, _, _ in runs),
        "range_hi": max(value for value, _, _ in runs),
        "estimable": True,
        "holds": True,
        "by_airport": [
            {
                "left_out": f"A{index}",
                "estimate": value,
                "n_treated": treated,
                "treated_weeks": 30 + index,
                "publishable": publishable,
            }
            for index, (value, treated, publishable) in enumerate(runs)
        ],
    }


def one(rows: list[dict[str, Any]], **where: Any) -> dict[str, Any]:
    (row,) = [row for row in rows if all(row[k] == v for k, v in where.items())]
    return row


# --- the publication rule ----------------------------------------------------


def test_reading_rounds_and_keeps_counts_as_integers() -> None:
    row = export.reading(block(1.23456789), MINIMUM)
    assert row["estimate"] == 1.2346
    assert (row["ci_lo"], row["ci_hi"]) == (0.9846, 1.4846)
    assert (row["n_treated"], row["n_control"]) == (400, 2000)
    assert all(isinstance(row[key], int) for key in ("n_treated", "n_cells"))


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"n_treated": MINIMUM - 1.0}, "under_min_flights"),
        ({"n_control": MINIMUM - 1.0}, "under_min_flights"),
        (
            {"estimable": False, "reason": "under_two_treated_weeks"},
            "under_two_treated_weeks",
        ),
    ],
)
def test_thin_or_missing_estimates_are_null(
    changes: dict[str, Any], reason: str
) -> None:
    thin = block(2.0, **changes)
    assert export.null_reason(thin, MINIMUM) == reason
    row = export.reading(thin, MINIMUM)
    assert [row[key] for key in ("estimate", "ci_lo", "ci_hi", "ci_method")] == [
        None,
        None,
        None,
        None,
    ]
    assert row["n_treated"] == int(thin["n_treated"])


def test_a_block_flagged_as_not_publishable_is_null_whatever_its_totals() -> None:
    # A weighted sum over classes: enough flights in all, too few in one class.
    thin = block(2.0, publishable=False)
    assert export.null_reason(thin, MINIMUM) == "under_min_flights"
    assert export.reading(thin, MINIMUM)["estimate"] is None
    # The counts decide for a block that carries no flag or a true one.
    assert export.null_reason(block(2.0, n_control=5.0), MINIMUM) == "under_min_flights"


def test_exactly_the_minimum_is_published() -> None:
    edge = block(2.0, n_treated=float(MINIMUM), n_control=float(MINIMUM))
    assert export.null_reason(edge, MINIMUM) is None
    assert export.reading(edge, MINIMUM)["estimate"] == 2.0


# --- rows of the files -------------------------------------------------------


def test_penalty_rows() -> None:
    rows = export.penalty(results(), PREREG)
    pooled = one(rows, scope="pooled", band="high", role="arrival")
    # P itself, with the interval that decides, in place of the analytic row.
    assert (pooled["ci_method"], pooled["ci_lo"], pooled["ci_hi"]) == (
        "bootstrap",
        2.4,
        3.7,
    )
    assert one(rows, scope="pooled", band="low", role="arrival")["estimate"] == 1.0
    assert one(rows, scope="pooled", band="high", role="placebo")["estimate"] == 0.05
    # The placebo of the other bands and high minus low, beside the registered one.
    assert [
        (row["band"], row["estimate"])
        for row in rows
        if (row["scope"], row["role"]) == ("pooled", "placebo")
    ] == [("high", 0.05), ("mid", -0.3), ("low", -0.4), ("difference", 0.45)]
    # Every row added after the first full run says so.
    assert {
        (row["scope"], row["role"], row["band"])
        for row in rows
        if not row["registered"]
    } == {
        ("pooled", "placebo", "mid"),
        ("pooled", "placebo", "low"),
        ("pooled", "placebo", "difference"),
        ("pooled", "placebo_benign_only", "high"),
        ("pooled", "placebo_benign_only", "low"),
        ("pooled", "placebo_before_shock", "high"),
        ("pooled", "placebo_after_shock", "high"),
        *(("l_standardised", "placebo", band) for band in export.L_BANDS),
    }
    assert (
        one(rows, scope="l_standardised", role="placebo", band="difference")["estimate"]
        == 0.6
    )
    fog = one(rows, scope="low_visibility", band="high")
    assert fog["eligible"] is True and fog["eligibility"]["wind"] is True
    snow = one(rows, scope="snow_ice", band="high")
    assert snow["estimate"] is None and snow["n_treated"] == 19
    assert snow["eligible"] is False and snow["eligibility"]["treated_weeks"] is False
    assert one(rows, scope="AAAA")["estimate"] == 2.5
    assert one(rows, scope="BBBB")["estimate"] is None
    assert [row["band"] for row in rows if row["scope"] == "l_standardised"] == [
        *export.L_BANDS,
        *export.L_BANDS,
    ]
    by_class = one(rows, scope="l_class:low_visibility", band="difference")
    assert (by_class["estimate"], by_class["weight"]) == (2.5, 0.7654)
    assert pooled["weight"] is None and pooled["eligible"] is None


def test_penalty_has_no_standardised_row_when_l_is_not_assessable() -> None:
    rows = export.penalty(
        results(l={"assessable": False, "class_rows": []}, placebo_l={}), PREREG
    )
    assert not [row for row in rows if row["scope"].startswith("l_")]


def test_sensitivity_rows() -> None:
    rows = export.sensitivity(results(), PREREG)
    assert [row["test"] for row in rows] == ["P", "P", "P", "P", "P", "P", "L"]
    assert [row["variant"] for row in rows if not row["registered"]] == [
        "cluster_month"
    ]
    assert set(rows[0]) == {
        "variant",
        "label",
        "role",
        "test",
        "registered",
        "estimate",
        "ci_lo",
        "ci_hi",
        "n_treated",
        "treated_weeks",
        "estimable",
        "holds",
    }
    left = one(rows, variant="leave_one_out")
    # A range around the primary estimate, with the smallest counts of the runs.
    assert (left["estimate"], left["ci_lo"], left["ci_hi"]) == (3.0, 2.8, 3.3)
    assert (left["n_treated"], left["treated_weeks"]) == (300, 30)


def test_leave_one_out_is_null_when_one_run_is_thin() -> None:
    thin = leave_one_out("P", [(2.8, 300.0, True), (3.3, 20.0, False)])
    found = results()
    found["variants"][-2] = thin
    left = one(export.sensitivity(found, PREREG), variant="leave_one_out")
    assert (left["estimate"], left["ci_lo"], left["ci_hi"]) == (None, None, None)
    assert left["n_treated"] == 20


def test_hub_rows() -> None:
    airports = [
        {
            "icao": icao,
            "iata": icao[:3],
            "city": icao.title(),
            "role": role,
            "in_weather_analysis": True,
        }
        for icao, role in (("AAAA", "study"), ("BBBB", "reserve"))
    ]
    found = export.hubs(results(), airports, PREREG)
    assert found["reliability"] is None  # undefined, never NaN
    first, second = found["airports"]
    assert (first["penalty_estimate"], first["penalty_shrunk"]) == (2.5, 2.7)
    assert (first["air_day_estimate"], first["reason"]) == (0.9, None)
    assert first["ratio_opensky_raw_2022"] == 1.2 and first["n_arrivals"] == 9000
    # No estimate under the minimum, so no shrunk value either, and a reason
    # for each of the two missing figures.
    assert second["penalty_estimate"] is None and second["penalty_shrunk"] is None
    assert second["air_day_estimate"] is None
    # The same two measures on days of the pooled classes alone, marked as added.
    assert (first["air_day_pooled_estimate"], first["n_pooled_days"]) == (0.8, 31)
    assert [
        first[f"ground_day_pooled_{key}"] for key in ("estimate", "ci_lo", "ci_hi")
    ] == [5.0, 4.0, 6.0]
    assert second["air_day_pooled_estimate"] is None
    assert second["ground_day_pooled_estimate"] is None
    assert found["pooled_days"] == {
        "registered": False,
        "classes": ["low_visibility"],
    }
    assert first["penalty_standardised_estimate"] == 2.2
    assert (
        first["penalty_standardised_ci_lo"],
        first["penalty_standardised_ci_hi"],
    ) == (
        1.95,
        2.45,
    )
    assert second["penalty_standardised_estimate"] is None
    assert found["standardised"] == {
        "registered": False,
        "weights": {"low_visibility": 0.7654, "thunderstorm": 0.2346},
        "n_airports": 1,
        "reliability": 0.6123,
        "rank_correlation": None,
    }
    assert second["reason"] == (
        f"penalty: fewer than {MINIMUM} flights on one side; air_day: "
        "no route, month and time of day holds both bad and clear weather"
    )


# --- the registered sentences ------------------------------------------------


def test_minutes_and_percent() -> None:
    assert export.minutes(3.449) == "3.4"
    assert export.minutes(-1.26) == "\u22121.3"
    assert export.minutes(-0.04) == "0.0"
    assert export.minutes(None) == export.UNKNOWN
    assert export.percent(0.7436) == "74"
    assert export.percent(None) == export.UNKNOWN


def _verdicts() -> list[dict[str, Any]]:
    lines = PREREG["headlines"]
    found = [
        {"p": "yes", "p_reason": None, "l": key.removeprefix("l_")}
        for key in lines["p_yes"]
    ]
    found.append({"p": "negligible", "p_reason": None, "l": "not_read"})
    found += [
        {"p": "inconclusive", "p_reason": reason, "l": "not_read"}
        for reason in PREREG["inconclusive_reasons"]
    ]
    return found


def test_every_verdict_and_reason_has_a_headline_that_fills() -> None:
    values = {name: f"<{name}>" for name in export.TRACE}
    seen = set()
    for verdict in _verdicts():
        template = export.headline_template(PREREG, verdict)
        text = export.fill(template, values)
        assert "{" not in text and "}" not in text
        names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
        assert all(f"<{name}>" in text for name in names)
        seen.add(template)
    assert len(seen) == 4 + 1 + len(PREREG["inconclusive_reasons"])
    lines = PREREG["headlines"]
    assert (
        export.headline_template(PREREG, {"p": "yes", "p_reason": None, "l": "no"})
        == (lines["p_yes"]["l_no"])
    )
    assert (
        export.headline_template(
            PREREG, {"p": "inconclusive", "p_reason": "placebo", "l": "not_read"}
        )
        == lines["p_inconclusive"]["placebo"]
    )


def test_unregistered_verdicts_and_placeholders_raise() -> None:
    with pytest.raises(ValueError, match="no headline"):
        export.headline_template(PREREG, {"p": "maybe", "p_reason": None, "l": "yes"})
    with pytest.raises(KeyError):
        export.headline_template(
            PREREG, {"p": "inconclusive", "p_reason": "other", "l": "not_read"}
        )
    with pytest.raises(ValueError, match="outside TRACE"):
        export.fill("{p_high} and {invented}", {"p_high": "1", "invented": "2"})


def test_placeholder_values_come_from_the_rows_of_the_files() -> None:
    found = results()
    hub_rows = [
        {"icao": "AAAA", "role": "study", "ratio_opensky_raw_2022": 1.2},
        {"icao": "CCCC", "role": "study", "ratio_opensky_raw_2022": 0.9},
        {"icao": "DDDD", "role": "study", "ratio_opensky_raw_2022": None},
        {"icao": "BBBB", "role": "reserve", "ratio_opensky_raw_2022": 1.4},
    ]
    summary = [
        {"icao": "AAAA", "ratio_2022": 0.7436},
        {"icao": "CCCC", "ratio_2022": 0.917},
        {"icao": "DDDD", "ratio_2022": 0.81},
        {"icao": "BBBB", "ratio_2022": 0.99},
    ]
    ground = [
        {
            "scope": "pooled",
            "band": "high",
            "estimate": 2.14,
            "ci_lo": 1.6,
            "ci_hi": 2.66,
        },
        {"scope": "pooled", "band": "low", "estimate": 9.0, "ci_lo": 8.0, "ci_hi": 9.9},
    ]
    counts = {"n_study": 3}
    penalty_rows = export.penalty(found, PREREG)
    values = export.placeholder_values(
        penalty_rows,
        export.sensitivity(found, PREREG),
        hub_rows,
        ground,
        summary,
        counts,
        PREREG,
    )
    assert set(values) == set(export.TRACE)
    assert (values["p_high"], values["p_lo"], values["p_hi"]) == ("3.0", "2.4", "3.7")
    assert (values["l_high"], values["l_low"], values["d"]) == ("3.2", "1.1", "2.1")
    assert (values["pl"], values["g"], values["g_lo"]) == ("0.1", "2.1", "1.6")
    # Study airports only: the reserve airport sets neither the range nor the count.
    assert (values["r_lo"], values["r_hi"], values["k_raw"]) == ("74", "92", "1")
    # The primary specification is not one of its own alternatives.
    assert values["n_hold"] == "1"
    # The subhead counts the arrivals of the pooled rows, as meta.json does.
    compared = export.arrivals_compared(penalty_rows)
    assert compared > 0
    assert (values["n_study"], values["n_arrivals"]) == ("3", f"{compared:,}")
    line = export.fill(PREREG["headlines"]["operations_line"], values)
    assert line == (
        "0.5 minutes per arrival in bad weather is 5 aircraft-hours for every "
        "600 arrivals that land in it."
    )


def test_arrivals_compared_counts_both_sides_of_the_pooled_rows() -> None:
    rows = export.penalty(results(), PREREG)
    # Pooled arrival rows of the fixture: high and low, 400 against 2,000 each.
    # The placebo, the classes, the airports and the L rows are other samples.
    assert export.arrivals_compared(rows) == 2 * (400 + 2000)
    assert export.arrivals_compared([]) == 0
    assert export.TRACE["n_arrivals"][:2] == (export.META, "counts.arrivals_compared")


def test_scope_line_names_the_months_and_the_kinds_of_weather() -> None:
    high = PREREG["load"]["high"]
    year = PREREG["baseline"]["year"]
    visibility = PREREG["weather"]["primary"]["low_visibility_below_m"]
    both = export.scope_line(
        results(eligible_classes=["thunderstorm", "low_visibility"]), PREREG
    )
    assert both == (
        f"The first figure covers months in which the airport handled at least "
        f"{high:.0%} of the traffic of the same month of {year}. Bad weather means "
        f"a thunderstorm at the airport or visibility under {visibility:,} m; "
        "snow or ice and strong wind are reported apart, and rain and other "
        "marginal hours are on neither side."
    )
    one_kind = export.scope_line(results(), PREREG)
    assert f"Bad weather means visibility under {visibility:,} m;" in one_kind
    assert "thunderstorms, snow or ice and strong wind are reported apart" in one_kind
    none = export.scope_line(results(eligible_classes=[]), PREREG)
    assert none.endswith(f"of {year}.") and "Bad weather means" not in none
    # Every class the plan can pool or report has its words.
    classes = set(PREREG["weather"]["adverse_classes"])
    assert classes == set(export.CLASS_CONDITIONS) == set(export.CLASS_NOUNS)


def test_missing_rows_read_as_unknown_in_a_sentence() -> None:
    found = results(l={"assessable": False, "class_rows": []})
    values = export.placeholder_values(
        export.penalty(found, PREREG),
        export.sensitivity(found, PREREG),
        [],
        [],
        [],
        {"n_study": 0},
        PREREG,
    )
    assert values["d"] == values["g"] == values["r_lo"] == export.UNKNOWN
    assert values["k_raw"] == "0"


def test_trace_entries_name_a_json_file_a_key_and_a_producer() -> None:
    files = {*official.FILES, *export.FLIGHT_FILES}
    for name, (file, key, producer) in export.TRACE.items():
        assert file in files, name
        assert key and producer, name


def test_render_is_stable_and_sorted() -> None:
    meta = {"b": 1, "a": {"d": None, "c": 2.5}}
    text = export.render(export.META, meta)
    assert text == export.render(export.META, json.loads(text))
    assert text.index('"a"') < text.index('"b"') and text.endswith("}\n")
    rows = [{"scope": "pooled", "estimate": 1.5, "band": "high"}]
    assert export.render(export.PENALTY, rows) == (
        '[\n{"band": "high", "estimate": 1.5, "scope": "pooled"}\n]\n'
    )
