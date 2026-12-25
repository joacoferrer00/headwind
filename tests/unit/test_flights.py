"""The flight analysis on small in-memory marts.

Two worlds: a handful of flights written by hand, where every rule of the
sample can be read off the rows, and a seeded random world of a few thousand
flights, where the panel-based estimates are compared with the estimator run
on the rows themselves.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import shutil
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pytest

from headwind import config
from headwind.analysis import estimator, flights, inference, official

PREREG = flights.load_prereg()
CLASSES = tuple(PREREG["weather"]["adverse_classes"])
CODE = {name: code for code, name in enumerate(CLASSES, start=1)}
RULES = flights.Rules(
    level=PREREG["inference"]["level"],
    min_flights=PREREG["inference"]["min_flights_published"],
    draws=20,
    seed=PREREG["inference"]["seed"],
)

FLIGHT_COLUMNS = """
    hub_icao varchar, hub_role varchar, route_key varchar, event_date date,
    year_month varchar, block_6h integer, iso_year_week integer,
    tracked_minutes_wins double, exposure_primary varchar,
    exposure_lenient varchar, exposure_strict varchar, exposure_hour_only varchar,
    exposure_plus7d varchar, hub_day_adverse_hours integer, day_class varchar,
    load_band varchar
"""


def iso_week(day: dt.date) -> int:
    year, week, _ = day.isocalendar()
    return year * 100 + week


# --- a world written by hand -------------------------------------------------


def hand_world(rows: list[dict[str, Any]]) -> duckdb.DuckDBPyConnection:
    """Marts with the given flights. Defaults describe a control arrival."""
    connection = config.connect(None)
    connection.execute(f"create table mart_flights_at_hub ({FLIGHT_COLUMNS})")
    connection.execute(
        "create table dim_airport as select * from (values "
        "('AAAA', 'study'), ('BBBB', 'study'), ('CCCC', 'reserve')) t(icao, role)"
    )
    connection.execute(
        "create table mart_weather_coverage as select icao, 2019 as year, "
        "icao <> 'BBBB' as in_weather_analysis from dim_airport"
    )
    for row in rows:
        day = dt.date.fromisoformat(row.get("event_date", "2019-03-05"))
        exposure = row.get("exposure_primary", "benign")
        hub = row.get("hub_icao", "AAAA")
        values = {
            "hub_icao": hub,
            "hub_role": "arrival",
            "route_key": f"XXXX-{hub}",
            "event_date": day,
            "year_month": day.strftime("%Y-%m"),
            "block_6h": 1,
            "iso_year_week": iso_week(day),
            "tracked_minutes_wins": 10.0,
            "exposure_primary": exposure,
            "exposure_lenient": exposure,
            "exposure_strict": exposure,
            "exposure_hour_only": exposure,
            "exposure_plus7d": "benign",
            "hub_day_adverse_hours": 0,
            "day_class": "benign",
            "load_band": "high",
            **row,
        }
        values["event_date"] = day
        connection.execute(
            "insert into mart_flights_at_hub values (" + ", ".join("?" * 16) + ")",
            list(values.values()),
        )
    return connection


def fog(minutes: float, **more: Any) -> dict[str, Any]:
    return {
        "tracked_minutes_wins": minutes,
        "exposure_primary": "low_visibility",
        "hub_day_adverse_hours": 3,
        "day_class": "adverse_low_visibility",
        **more,
    }


HAND_ROWS: list[dict[str, Any]] = [
    fog(14.0),
    fog(16.0, event_date="2019-03-12"),
    {"tracked_minutes_wins": 10.0},
    {"tracked_minutes_wins": 12.0, "event_date": "2019-03-12"},
    # Benign exposure on a day with an adverse hour: on neither side.
    {"tracked_minutes_wins": 100.0, "hub_day_adverse_hours": 2},
    # Marginal exposure: on neither side.
    {"tracked_minutes_wins": 200.0, "exposure_primary": "marginal"},
    # An airport-year outside the weather analysis: never read.
    fog(500.0, hub_icao="BBBB"),
    {"tracked_minutes_wins": 0.0, "hub_icao": "BBBB"},
]


def test_sample_rules_on_rows_written_by_hand() -> None:
    connection = hand_world(HAND_ROWS)
    panel = flights.load_panel(connection, PREREG, flights.Sample())
    everything = np.ones(len(panel.cell), dtype=bool)

    assert set(panel.hub.tolist()) == {0}  # BBBB is outside the weather analysis
    assert panel.flights.sum() == 4  # two treated, two control
    found = flights.term(panel, [CODE["low_visibility"]], everything)
    assert found is not None
    assert found.fit.beta == pytest.approx(15.0 - 11.0)
    assert (found.fit.n_treated, found.fit.n_control, found.fit.n_cells) == (2, 2, 1)
    assert found.fit.treated_weeks == 2
    assert flights.term(panel, [CODE["thunderstorm"]], everything) is None
    assert flights.term(panel, [], everything) is None


def test_any_benign_control_takes_the_benign_arrival_of_an_adverse_day() -> None:
    connection = hand_world(HAND_ROWS)
    panel = flights.load_panel(connection, PREREG, flights.Sample(control="any_benign"))
    found = flights.term(
        panel, [CODE["low_visibility"]], np.ones(len(panel.cell), dtype=bool)
    )
    assert found is not None
    assert found.fit.n_control == 3
    assert found.fit.beta == pytest.approx(15.0 - (10.0 + 12.0 + 100.0) / 3)


def test_day_exposure_compares_adverse_days_with_benign_days() -> None:
    rows = [
        *HAND_ROWS,
        # Benign exposure on a day classed adverse: treated under the day exposure.
        {
            "tracked_minutes_wins": 20.0,
            "hub_day_adverse_hours": 4,
            "day_class": "adverse_low_visibility",
        },
    ]
    connection = hand_world(rows)
    panel = flights.load_panel(
        connection, PREREG, flights.Sample(exposure="day_class", control="benign_day")
    )
    found = flights.term(
        panel, [CODE["low_visibility"]], np.ones(len(panel.cell), dtype=bool)
    )
    assert found is not None
    assert found.fit.n_treated == 3
    # Control: every arrival on a day classed benign, whatever its hour class.
    assert found.fit.n_control == 4
    assert found.fit.beta == pytest.approx(50.0 / 3 - (10.0 + 12.0 + 100.0 + 200.0) / 4)


def test_placebo_sample_is_the_control_flights_split_by_later_weather() -> None:
    rows = [
        fog(999.0),  # treated today: outside the placebo sample
        {"tracked_minutes_wins": 11.0, "exposure_plus7d": "low_visibility"},
        {"tracked_minutes_wins": 10.0, "exposure_plus7d": "benign"},
        {"tracked_minutes_wins": 12.0, "exposure_plus7d": "strong_wind"},
        {"tracked_minutes_wins": 14.0, "exposure_plus7d": "marginal"},
        {"tracked_minutes_wins": 500.0, "exposure_plus7d": "unknown"},
        {"tracked_minutes_wins": 700.0, "hub_day_adverse_hours": 1},
    ]
    connection = hand_world(rows)
    panel = flights.load_panel(
        connection, PREREG, flights.Sample(exposure="exposure_plus7d", placebo=True)
    )
    everything = np.ones(len(panel.cell), dtype=bool)
    assert panel.flights.sum() == 4
    found = flights.term(
        panel, [CODE["low_visibility"]], everything, rest_is_control=True
    )
    assert found is not None
    assert found.fit.n_control == 3  # benign, strong wind and marginal a week later
    assert found.fit.beta == pytest.approx(11.0 - 12.0)

    strict = flights.load_panel(
        connection,
        PREREG,
        flights.Sample(
            exposure="exposure_plus7d", placebo=True, placebo_benign_only=True
        ),
    )
    found = flights.term(
        strict,
        [CODE["low_visibility"]],
        np.ones(len(strict.cell), dtype=bool),
    )
    assert found is not None
    assert found.fit.n_control == 1  # only the flight with a benign hour later
    assert found.fit.beta == pytest.approx(11.0 - 10.0)


def test_dropped_dates_leave_the_sample() -> None:
    connection = hand_world(HAND_ROWS)
    sample = flights.Sample(dropped_dates=("2019-03-12",))
    panel = flights.load_panel(connection, PREREG, sample)
    assert panel.flights.sum() == 2
    assert set(panel.week.tolist()) == {iso_week(dt.date(2019, 3, 5))}
    with pytest.raises(ValueError):
        flights.load_panel(
            connection, PREREG, flights.Sample(dropped_dates=("2019-03-12'; --",))
        )


def test_top_adverse_dates_takes_the_registered_share_of_dates() -> None:
    rows = [fog(10.0, event_date="2019-03-12")] * 3 + [fog(10.0)]
    rows += [
        {"event_date": (dt.date(2019, 4, 1) + dt.timedelta(days=i)).isoformat()}
        for i in range(148)
    ]
    connection = hand_world(rows)
    # 150 dates with an arrival: 1% is 1.5 dates, rounded up to 2.
    assert flights.top_adverse_dates(connection, PREREG, 0.01) == (
        "2019-03-12",
        "2019-03-05",
    )
    # Dates without an adverse arrival are never dropped.
    assert len(flights.top_adverse_dates(connection, PREREG, 0.5)) == 2


def test_a_block_needs_two_treated_weeks_and_flags_small_samples() -> None:
    connection = hand_world(HAND_ROWS)
    panel = flights.load_panel(connection, PREREG, flights.Sample())
    everything = np.ones(len(panel.cell), dtype=bool)
    code = CODE["low_visibility"]

    row = flights.block([flights.term(panel, [code], everything)], [1.0], RULES)
    assert row["estimable"] and row["estimate"] == pytest.approx(4.0)
    assert row["df"] == 1
    assert not row["publishable"]  # 2 treated flights, under the registered 30
    assert flights.as_estimate(row) == (row["estimate"], row["ci_lo"], row["ci_hi"])

    one_week = panel.week == iso_week(dt.date(2019, 3, 5))
    row = flights.block([flights.term(panel, [code], one_week)], [1.0], RULES)
    assert not row["estimable"] and row["reason"] == "under_two_treated_weeks"
    assert flights.as_estimate(row) is None

    row = flights.block([None], [1.0], RULES)
    assert not row["estimable"] and row["reason"] == "no_contributing_cell"


def test_publishable_needs_the_minimum_on_both_sides() -> None:
    minimum = RULES.min_flights
    treated = [
        fog(14.0, event_date="2019-03-05" if index % 2 else "2019-03-12")
        for index in range(minimum)
    ]
    control = [{"tracked_minutes_wins": 10.0}] * minimum
    code = CODE["low_visibility"]

    def publishable(rows: list[dict[str, Any]]) -> bool:
        panel = flights.load_panel(hand_world(rows), PREREG, flights.Sample())
        found = flights.term(panel, [code], np.ones(len(panel.cell), dtype=bool))
        row = flights.block([found], [1.0], RULES)
        assert row["estimable"]
        return bool(row["publishable"])

    assert publishable(treated + control)
    assert not publishable(treated[1:] + control)
    # Enough treated flights against a handful of control flights is as thin.
    assert not publishable(treated + control[1:])
    assert flights.enough_flights(minimum, minimum, minimum)
    assert not flights.enough_flights(10 * minimum, minimum - 1, minimum)


def test_week_numbers_are_consecutive_across_a_year_end() -> None:
    labels = np.array([201952, 202001, 202002, 202053, 202101, 201952])
    numbers = flights.week_number(labels)
    assert np.diff(numbers[:3]).tolist() == [1, 1]
    assert numbers[4] - numbers[3] == 1  # 2020 has 53 ISO weeks
    assert numbers[5] == numbers[0]
    assert flights.next_month(202002) == 202003
    assert flights.next_month(202012) == 202101


def test_a_standardised_gap_is_as_thin_as_its_thinnest_class() -> None:
    minimum = RULES.min_flights
    days = ("2019-03-05", "2019-03-12")
    rows: list[dict[str, Any]] = [{"tracked_minutes_wins": 10.0}] * minimum
    rows += [fog(14.0, event_date=days[index % 2]) for index in range(minimum)]
    storm = {
        "tracked_minutes_wins": 20.0,
        "exposure_primary": "thunderstorm",
        "hub_day_adverse_hours": 3,
    }
    rows += [{**storm, "event_date": day} for day in days]
    panel = flights.load_panel(hand_world(rows), PREREG, flights.Sample())
    everything = np.ones(len(panel.cell), dtype=bool)
    terms = [
        flights.term(panel, [CODE[name]], everything)
        for name in ("low_visibility", "thunderstorm")
    ]
    row = flights.standardised(terms, [0.75, 0.25], RULES)
    assert row["estimate"] == pytest.approx(0.75 * 4.0 + 0.25 * 10.0)
    assert row["min_class_treated"] == 2
    # 32 treated flights in all, and the thunderstorm class holds 2 of them.
    assert flights.block(terms, [0.75, 0.25], RULES)["publishable"]
    assert not row["publishable"]
    assert flights.standardised(terms[:1], [1.0], RULES)["publishable"]
    missing = flights.standardised([terms[0], None], [0.75, 0.25], RULES)
    assert not missing["estimable"] and missing["min_class_treated"] == 0
    assert not flights.standardised([], [], RULES)["estimable"]


# --- a seeded random world ---------------------------------------------------

HUBS = ("AAAA", "BBBB", "CCCC")
ROLES = ("study", "study", "reserve")
FIRST_DAY = dt.date(2019, 1, 1)
N_DAYS = 731  # 2019 and 2020
EFFECT = {
    "low_visibility": {"high": 4.0, "mid": 2.5, "low": 1.0},
    "thunderstorm": {"high": 2.0, "mid": 2.0, "low": 2.0},
    "snow_ice": {"high": 3.0, "mid": 3.0, "low": 3.0},
    "marginal": {"high": 1.0, "mid": 1.0, "low": 1.0},
}


def random_world(
    departure_effect: float = 0.0, n_arrivals: int = 24_000
) -> duckdb.DuckDBPyConnection:
    """Marts of a small world with known effects and both load bands."""
    rng = np.random.default_rng(11)
    days = [FIRST_DAY + dt.timedelta(days=i) for i in range(N_DAYS)]
    day_text = np.array([day.isoformat() for day in days], dtype=object)
    month_text = np.array([day.strftime("%Y-%m") for day in days], dtype=object)
    week = np.array([iso_week(day) for day in days])
    # 2019 and the first quarter of 2020 are busy, the rest of 2020 is quiet.
    quiet = np.array([day >= dt.date(2020, 4, 1) for day in days])
    snow_season = np.array([day < dt.date(2019, 2, 1) for day in days])
    names = np.array(
        ["benign", "marginal", "low_visibility", "thunderstorm", "strong_wind"],
        dtype=object,
    )

    def draw(n: int, role: str, effect_scale: float) -> dict[str, Any]:
        hub = rng.integers(0, 3, size=n)
        day = rng.integers(0, N_DAYS, size=n)
        spoke = rng.integers(0, 3, size=n)
        exposure = names[rng.choice(5, size=n, p=[0.60, 0.16, 0.11, 0.09, 0.04])]
        snow = snow_season[day] & (rng.random(n) < 0.3)
        exposure = np.where(snow, "snow_ice", exposure).astype(object)
        mild = np.isin(exposure, ["benign", "marginal"])
        adverse_hours = np.where(mild & (rng.random(n) < 0.85), 0, 3)
        band = np.where(quiet[day], np.where(hub == 2, "mid", "low"), "high")
        effect = np.array(
            [
                EFFECT.get(name, {}).get(load, 0.0)
                for name, load in zip(exposure, band, strict=True)
            ]
        )
        hub_names = np.array(HUBS, dtype=object)[hub]
        spokes = np.array(
            [f"S{k}{'ABC'[h]}X" for h, k in zip(hub, spoke, strict=True)], dtype=object
        )
        route = (
            spokes + "-" + hub_names if role == "arrival" else hub_names + "-" + spokes
        )
        relaxed = np.where(
            (exposure == "marginal") & (rng.random(n) < 0.25),
            "low_visibility",
            exposure,
        ).astype(object)
        tight = np.where(
            (exposure == "low_visibility") & (rng.random(n) < 0.3), "marginal", exposure
        ).astype(object)
        hour_only = np.where(
            ~mild & (rng.random(n) < 0.2), "marginal", exposure
        ).astype(object)
        later = np.array([*names, "unknown"], dtype=object)[
            rng.choice(6, size=n, p=[0.58, 0.16, 0.11, 0.09, 0.04, 0.02])
        ]
        day_class = np.where(
            mild,
            np.where(
                (exposure == "benign") & (adverse_hours == 0), "benign", "marginal"
            ),
            "adverse_" + exposure,
        ).astype(object)
        return {
            "hub_icao": hub_names,
            "hub_role": np.full(n, role, dtype=object),
            "route_key": route,
            "event_date": day_text[day],
            "year_month": month_text[day],
            "block_6h": rng.integers(0, 4, size=n),
            "iso_year_week": week[day],
            "tracked_minutes_wins": 60.0
            + 15.0 * spoke
            + effect_scale * effect
            + (departure_effect if role == "departure" else 0.0)
            * (exposure == "thunderstorm")
            + rng.normal(0.0, 1.0, size=n),
            "exposure_primary": exposure,
            "exposure_lenient": relaxed,
            "exposure_strict": tight,
            "exposure_hour_only": hour_only,
            "exposure_plus7d": later,
            "hub_day_adverse_hours": adverse_hours,
            "day_class": day_class,
            "load_band": band.astype(object),
        }

    arrivals = draw(n_arrivals, "arrival", 1.0)
    departures = draw(n_arrivals // 2, "departure", 0.0)
    # DuckDB reads this local dict of arrays by its name in the statement below.
    mart = {  # noqa: F841
        key: np.concatenate([arrivals[key], departures[key]]) for key in arrivals
    }
    connection = config.connect(None)
    connection.execute(f"create table mart_flights_at_hub ({FLIGHT_COLUMNS})")
    connection.execute("insert into mart_flights_at_hub select * from mart")
    connection.execute(
        "create table dim_airport as select * from (values "
        "('AAAA', 'study'), ('BBBB', 'study'), ('CCCC', 'reserve')) t(icao, role)"
    )
    connection.execute(
        "create table mart_weather_coverage as select icao, y as year, "
        "true as in_weather_analysis from dim_airport, (values (2019), (2020)) t(y)"
    )
    # Airport-days: adverse days carry 6 weather-coded minutes per arrival.
    connection.execute(
        """
        create table mart_airport_day as
        select
            a.icao,
            2019 as year,
            date '2019-01-01' + cast(row_number() over (partition by a.icao) as integer)
                as flight_date,
            '2019-01' as year_month,
            201901 as iso_year_week,
            'high' as load_band,
            c.day_class,
            100 as arrivals,
            case when c.day_class like 'adverse_%' then 600 else 0 end
                as delay_weather_min,
            case
                when c.day_class like 'adverse_%' then 650
                when c.day_class = 'marginal' then 90
                else 25
            end as delay_total_min
        from dim_airport as a
        cross join (
            select 'benign' as day_class, 60 as n union all
            select 'marginal', 25 union all
            select 'adverse_low_visibility', 6 union all
            select 'adverse_thunderstorm', 5 union all
            select 'adverse_snow_ice', 2 union all
            select 'adverse_strong_wind', 2
        ) as c
        cross join range(c.n)
        """
    )
    connection.execute(
        """
        create table mart_airport_month as
        select
            a.icao,
            2022 as year,
            cast(800 + 50 * row_number() over (order by a.icao) as bigint)
                as official_movements,
            cast(1000 as bigint) as baseline_movements,
            cast(950 as bigint) as movements_2018,
            cast(1000 as bigint) as movements_2019
        from dim_airport as a
        """
    )
    connection.execute(
        """
        create table mart_capture_month as
        select * from (values
            ('AAAA', 2019, 600, 1000), ('AAAA', 2022, 720, 800),
            ('BBBB', 2019, 900, 1000), ('BBBB', 2022, 810, 900),
            ('CCCC', 2019, 500, 1000), ('CCCC', 2022, 900, 950)
        ) t(icao, year, opensky_movements, official_movements_covered)
        """
    )
    return connection


@pytest.fixture(scope="module")
def world() -> duckdb.DuckDBPyConnection:
    return random_world()


@pytest.fixture(scope="module")
def results(world: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    return flights.analyse(world, PREREG, draws=20)


def by_rows(
    connection: duckdb.DuckDBPyConnection, treated: str, where: str
) -> estimator.Fit | None:
    """The estimator on the flights themselves, with the registered control."""
    rows = connection.execute(
        f"""
        select
            tracked_minutes_wins,
            {treated} as treated,
            route_key || '|' || year_month || '|' || block_6h as cell,
            iso_year_week
        from mart_flights_at_hub
        where ({treated} or (exposure_primary = 'benign' and hub_day_adverse_hours = 0))
            and {where}
        order by cell, iso_year_week, tracked_minutes_wins
        """
    ).fetchall()
    minutes, is_treated, cell, week = zip(*rows, strict=True)
    return estimator.within_cell(minutes, is_treated, cell, week)


def variant(results: dict[str, Any], name: str, test: str) -> dict[str, Any]:
    (row,) = [
        row
        for row in results["variants"]
        if row["variant"] == name and row["test"] == test
    ]
    return row


def gap(results: dict[str, Any], scope: str, band: str, role: str) -> dict[str, Any]:
    (row,) = [
        row
        for row in results["gaps"]
        if (row["scope"], row["band"], row["role"]) == (scope, band, role)
    ]
    return row


STUDY_HIGH = (
    "hub_role = 'arrival' and hub_icao in ('AAAA', 'BBBB') and load_band = 'high'"
)
POOLED = "exposure_primary in ('thunderstorm', 'low_visibility')"


def test_the_panel_gives_the_estimate_of_the_rows(
    world: duckdb.DuckDBPyConnection,
) -> None:
    panel = flights.load_panel(world, PREREG, flights.Sample())
    rows = panel.study & flights.Bands().rows(panel, "high")
    found = flights.term(panel, [CODE["thunderstorm"], CODE["low_visibility"]], rows)
    direct = by_rows(world, POOLED, STUDY_HIGH)
    assert found is not None and direct is not None
    assert found.fit.beta == pytest.approx(direct.beta, abs=1e-9)
    assert found.fit.n_treated == direct.n_treated
    assert found.fit.n_control == direct.n_control
    assert found.fit.n_cells == direct.n_cells
    assert found.fit.treated_weeks == direct.treated_weeks
    np.testing.assert_array_equal(found.fit.weeks, direct.weeks)
    np.testing.assert_allclose(found.fit.scores, direct.scores, atol=1e-12)
    assert inference.cluster_variance(found.fit.scores) == pytest.approx(
        inference.cluster_variance(direct.scores)
    )


def test_eligibility_is_computed_once_and_snow_stays_out(
    results: dict[str, Any],
) -> None:
    assert results["eligible_classes"] == ["thunderstorm", "low_visibility"]
    classes = results["eligibility"]
    for name in ("thunderstorm", "low_visibility"):
        assert classes[name]["passes"] == {
            "lift": True,
            "treated_weeks": True,
            "wind": True,
        }
    snow = classes["snow_ice"]
    assert 0 < snow["treated_weeks"] < PREREG["eligibility"]["treated_weeks"]
    assert snow["passes"]["lift"] and not snow["passes"]["treated_weeks"]
    assert not snow["eligible"]
    wind = classes["strong_wind"]  # passes every rule, registered as descriptive
    assert all(wind["passes"].values())
    assert not wind["candidate"] and not wind["eligible"]
    # 20 adverse days of 100 arrivals carry all weather minutes: lift = 100 / 15.
    assert classes["low_visibility"]["lift"] == pytest.approx(100 / 15)
    assert classes["low_visibility"]["delay_per_arrival"] == {
        "benign": 0.25,
        "marginal": 0.9,
        "adverse": 6.5,
    }


def test_p_is_the_pooled_gap_of_the_eligible_classes_at_high_load(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    direct = by_rows(world, POOLED, STUDY_HIGH)
    assert direct is not None
    p = results["p"]
    assert p["estimate"] == pytest.approx(direct.beta, abs=1e-9)
    assert p["n_treated"] == direct.n_treated
    assert p["treated_weeks"] == direct.treated_weeks
    assert p["bootstrap_draws"] == 20
    # The wider of the two intervals decides.
    assert p["ci_hi"] - p["ci_lo"] == pytest.approx(
        max(p["analytic_hi"] - p["analytic_lo"], p["bootstrap_hi"] - p["bootstrap_lo"])
    )
    assert gap(results, "pooled", "high", "arrival")["estimate"] == p["estimate"]
    assert results["verdicts"]["p"] == "yes"
    assert results["verdicts"]["n_holding_p"] == 4


def test_gaps_recover_the_effects_of_the_world(results: dict[str, Any]) -> None:
    for name in ("low_visibility", "thunderstorm"):
        for band in ("high", "low"):
            row = gap(results, name, band, "arrival")
            assert row["estimate"] == pytest.approx(EFFECT[name][band], abs=0.25)
        assert abs(gap(results, name, "high", "departure")["estimate"]) < 0.25
    # The reserve airport is the only one with mid-load months: no study cell.
    assert not gap(results, "pooled", "mid", "arrival")["estimable"]


def test_placebo_is_near_zero_and_passes(results: dict[str, Any]) -> None:
    placebo = results["placebo"]
    assert placebo["estimable"] and abs(placebo["estimate"]) < 0.25
    assert placebo["passes"]


def test_placebo_is_reported_in_the_other_bands_without_a_verdict(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    bands = results["placebo_bands"]
    assert set(bands) == {"mid", "low", "difference"}
    assert all("passes" not in row for row in bands.values())
    low = bands["low"]
    assert low["estimable"] and abs(low["estimate"]) < 0.25
    assert not bands["mid"]["estimable"]  # no study airport has a mid-load month
    assert bands["difference"]["estimate"] == pytest.approx(
        results["placebo"]["estimate"] - low["estimate"]
    )
    # The same sample rule as the registered placebo, in the low band.
    rows = world.execute(
        """
        select
            tracked_minutes_wins,
            exposure_plus7d in ('thunderstorm', 'low_visibility'),
            route_key || '|' || year_month || '|' || block_6h,
            iso_year_week
        from mart_flights_at_hub
        where hub_role = 'arrival' and hub_icao in ('AAAA', 'BBBB')
            and load_band = 'low' and exposure_primary = 'benign'
            and hub_day_adverse_hours = 0 and exposure_plus7d <> 'unknown'
        order by 3, 4, 1
        """
    ).fetchall()
    direct = estimator.within_cell(*zip(*rows, strict=True))
    assert direct is not None
    assert low["estimate"] == pytest.approx(direct.beta, abs=1e-9)
    assert low["n_treated"] == direct.n_treated


def test_the_placebo_of_the_busy_months_is_split_at_the_shock(
    results: dict[str, Any],
) -> None:
    parts = results["placebo_periods"]
    assert set(parts) == {flights.PLACEBO_BEFORE, flights.PLACEBO_AFTER}
    n_treated = sum(row["n_treated"] for row in parts.values())
    assert n_treated == results["placebo"]["n_treated"]
    assert abs(parts[flights.PLACEBO_BEFORE]["estimate"]) < 0.5
    # The other control reading, in every band.
    assert set(results["placebo_benign_only"]) == set(flights.BANDS)


def test_l_is_the_weighted_sum_of_the_class_differences(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    out = results["l"]
    assert out["classes"] == ["thunderstorm", "low_visibility"]
    assert sum(out["weights"].values()) == pytest.approx(1.0)
    rows = {row["class"]: row for row in out["class_rows"]}
    treated = {name: rows[name]["high"]["n_treated"] for name in out["classes"]}
    for name in out["classes"]:
        assert out["weights"][name] == pytest.approx(
            treated[name] / sum(treated.values())
        )
        assert rows[name]["participates"]
        assert rows[name]["difference"]["estimate"] == pytest.approx(
            rows[name]["high"]["estimate"] - rows[name]["low"]["estimate"]
        )
    difference = sum(
        out["weights"][name] * rows[name]["difference"]["estimate"]
        for name in out["classes"]
    )
    assert out["difference"]["estimate"] == pytest.approx(difference, abs=1e-9)
    assert out["high"]["estimate"] - out["low"]["estimate"] == pytest.approx(
        out["difference"]["estimate"], abs=1e-9
    )
    # Thunderstorm costs the same in both bands, low visibility 3 minutes less.
    assert rows["thunderstorm"]["difference"]["estimate"] == pytest.approx(0.0, abs=0.3)
    assert rows["low_visibility"]["difference"]["estimate"] == pytest.approx(
        3.0, abs=0.3
    )
    # Every route of the two study airports flies in both bands.
    assert rows["low_visibility"]["routes"] == 6
    direct = by_rows(world, "exposure_primary = 'low_visibility'", STUDY_HIGH)
    assert direct is not None
    assert rows["low_visibility"]["high"]["estimate"] == pytest.approx(direct.beta)
    assert results["verdicts"]["l"] == "yes"


def test_l_variance_comes_from_the_combined_week_scores(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    panel = flights.load_panel(world, PREREG, flights.Sample())
    weights = results["l"]["weights"]
    fits, coefficients = [], []
    for sign, band in ((1.0, "high"), (-1.0, "low")):
        for name, weight in weights.items():
            terms, _ = flights.l_terms(panel, CODE[name], flights.Bands(), panel.study)
            found = terms[band]
            assert found is not None
            fits.append(found.fit)
            coefficients.append(sign * weight)
    combination = inference.combine(fits, coefficients)
    interval = inference.analytic_interval(
        combination.estimate,
        combination.scores,
        combination.treated_weeks,
        PREREG["inference"]["level"],
    )
    assert interval is not None
    out = results["l"]["difference"]
    assert out["se"] == pytest.approx(interval.se)
    assert (out["analytic_lo"], out["analytic_hi"]) == pytest.approx(
        (interval.lo, interval.hi)
    )
    assert out["df"] == min(fit.treated_weeks for fit in fits) - 1


def test_every_registered_variant_has_its_rows(results: dict[str, Any]) -> None:
    expected = {("primary", "P"), ("primary", "L")}
    for spec in PREREG["decision_specs"]:
        expected |= {(spec["p_id"], "P"), (spec["l_id"], "L")}
    for spec in PREREG["reported_specs"]:
        if spec["needs"] == "flights":
            expected |= {(spec["id"], "P"), (spec["id"], "L")}
    found = [(row["variant"], row["test"]) for row in results["variants"]]
    assert len(found) == len(set(found))
    registered = {
        (row["variant"], row["test"])
        for row in results["variants"]
        if row["registered"]
    }
    assert registered == expected
    roles = {row["variant"]: row["role"] for row in results["variants"]}
    assert roles["lenient"] == "decision" and roles["top25"] == "reported"
    # Versions added after the first full run are marked and enter no rule.
    added = [row for row in results["variants"] if not row["registered"]]
    assert {(row["variant"], row["test"]) for row in added} == {
        ("cluster_2week", "P"),
        ("cluster_2week", "L"),
        ("cluster_month", "P"),
        ("cluster_month", "L"),
        (flights.PERIOD_BEFORE, "P"),
        (flights.PERIOD_AFTER, "P"),
        (flights.PERIOD_DIFFERENCE, "L"),
        (flights.MORE_DRAWS, "P"),
        (flights.MORE_DRAWS, "L"),
        (flights.BEFORE_LOW, "L"),
        (flights.SAME_ERA, "L"),
        (flights.SAME_ERA_MONTH, "L"),
        (f"{flights.SAME_ERA}_thunderstorm", "L"),
        (f"{flights.SAME_ERA}_low_visibility", "L"),
        (flights.NET_OF_PLACEBO, "L"),
        (flights.SAME_ERA_NET, "L"),
        (f"{flights.NET_OF_PLACEBO}_thunderstorm", "L"),
        (f"{flights.NET_OF_PLACEBO}_low_visibility", "L"),
        (f"{flights.SAME_ERA_NET}_thunderstorm", "L"),
        (f"{flights.SAME_ERA_NET}_low_visibility", "L"),
        (flights.COMMON_ROUTES, "L"),
        (flights.ALL_ROUTE_WEIGHTS, "L"),
    }
    assert {row["role"] for row in added} == {"reported"}
    assert results["verdicts"]["n_holding_p"] == sum(
        row["holds"]
        for row in results["variants"]
        if row["role"] == "decision"
        and row["test"] == "P"
        and row["variant"] != "primary"
    )


def test_wider_clusters_keep_the_estimate_and_change_the_variance(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    rows = world.execute(
        f"""
        select
            tracked_minutes_wins,
            {POOLED},
            route_key || '|' || year_month || '|' || block_6h,
            cast(replace(year_month, '-', '') as integer)
        from mart_flights_at_hub
        where ({POOLED} or (exposure_primary = 'benign' and hub_day_adverse_hours = 0))
            and {STUDY_HIGH}
        order by 3, 4, 1
        """
    ).fetchall()
    by_month = estimator.within_cell(*zip(*rows, strict=True))
    assert by_month is not None
    interval = inference.fit_interval(by_month, PREREG["inference"]["level"])
    assert interval is not None
    row = variant(results, "cluster_month", "P")
    assert row["estimate"] == pytest.approx(results["p"]["estimate"], abs=1e-9)
    assert row["se"] == pytest.approx(interval.se)
    assert (row["ci_lo"], row["ci_hi"]) == pytest.approx((interval.lo, interval.hi))
    assert row["treated_weeks"] == by_month.treated_weeks <= 15  # months, not weeks
    assert row["ci_method"] == "analytic"

    fortnight = variant(results, "cluster_2week", "P")
    assert fortnight["estimate"] == pytest.approx(results["p"]["estimate"], abs=1e-9)
    weeks = results["p"]["treated_weeks"]
    assert weeks / 2 <= fortnight["treated_weeks"] < weeks
    for name in ("cluster_2week", "cluster_month"):
        assert variant(results, name, "L")["estimate"] == pytest.approx(
            results["l"]["difference"]["estimate"], abs=1e-9
        )
        assert variant(results, name, "L")["se"] != results["l"]["difference"]["se"]

    panel = flights.load_panel(world, PREREG, flights.Sample())
    with pytest.raises(ValueError, match="unknown cluster"):
        flights.cluster_labels(panel, "cluster_year")


def test_weekly_scores_of_p_are_checked_for_serial_correlation(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    direct = by_rows(world, POOLED, STUDY_HIGH)
    assert direct is not None
    found = results["clustering"]
    assert found["cluster"] == PREREG["inference"]["cluster"]
    assert found["weeks"] == len(direct.weeks)
    r, pairs = inference.lag1_correlation(
        flights.week_number(direct.weeks), direct.scores
    )
    assert (found["week_lag1_r"], found["week_lag1_pairs"]) == (pytest.approx(r), pairs)
    assert pairs == len(direct.weeks) - 1  # every week of the busy period is present
    assert abs(r) < 0.5  # the flights of this world are independent draws
    # The same check on D, whose scores run over the weeks of both bands.
    assert found["difference_week_lag1_pairs"] > pairs
    assert abs(found["difference_week_lag1_r"]) < 0.5


def test_the_high_band_is_split_at_the_end_of_the_pre_shock_window(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    # Every month up to 2020-02 is busy here, so "before" is the calendar variant.
    before = variant(results, flights.PERIOD_BEFORE, "P")
    assert before["estimate"] == pytest.approx(
        variant(results, "pre_shock_high", "P")["estimate"]
    )
    direct = by_rows(world, POOLED, f"{STUDY_HIGH} and year_month > '2020-02'")
    assert direct is not None
    after = variant(results, flights.PERIOD_AFTER, "P")
    assert after["estimate"] == pytest.approx(direct.beta, abs=1e-9)
    assert after["n_treated"] == direct.n_treated
    assert before["n_treated"] + after["n_treated"] == results["p"]["n_treated"]

    # The difference is built as L is: per class, on routes with a contributing
    # cell in both periods, with the weights of L.
    panel = flights.load_panel(world, PREREG, flights.Sample())
    periods = flights.Bands({"high": (201901, 202002), "low": (202003, 202212)})
    high = panel.study & flights.Bands().rows(panel, "high")
    expected = 0.0
    for name, weight in results["l"]["weights"].items():
        terms, _ = flights.l_terms(panel, CODE[name], periods, high)
        assert terms["high"] is not None and terms["low"] is not None
        expected += weight * (terms["high"].fit.beta - terms["low"].fit.beta)
    difference = variant(results, flights.PERIOD_DIFFERENCE, "L")
    assert difference["estimate"] == pytest.approx(expected, abs=1e-9)
    # The effects of this world do not change inside the busy period.
    assert abs(difference["estimate"]) < 0.5


def test_each_busy_period_is_set_against_the_quiet_months(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    weights = results["l"]["weights"]
    for name, where in (
        (flights.BEFORE_LOW, "year_month <= '2020-02'"),
        (flights.SAME_ERA, "year_month > '2020-02'"),
    ):
        # Every route of the two study airports flies in both bands.
        expected = 0.0
        for kind, weight in weights.items():
            treated = f"exposure_primary = '{kind}'"
            busy = by_rows(world, treated, f"{STUDY_HIGH} and {where}")
            quiet = by_rows(world, treated, STUDY_HIGH.replace("'high'", "'low'"))
            assert busy is not None and quiet is not None
            expected += weight * (busy.beta - quiet.beta)
            if name == flights.SAME_ERA:
                alone = variant(results, f"{name}_{kind}", "L")
                assert alone["estimate"] == pytest.approx(busy.beta - quiet.beta)
        assert variant(results, name, "L")["estimate"] == pytest.approx(expected)
    # One busy month after the shock in this world: a cluster count of one gives
    # no interval, and the row says so.
    by_month = variant(results, flights.SAME_ERA_MONTH, "L")
    assert not by_month["estimable"]
    assert by_month["reason"] == "under_two_treated_weeks"


def test_the_placebo_difference_is_built_as_l_is_and_taken_off_d(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    # One class a week later against the flights the pooled placebo calls control:
    # benign, marginal, strong wind and snow or ice, never the other pooled class.
    clear = "exposure_primary = 'benign' and hub_day_adverse_hours = 0"
    expected = 0.0
    by_kind: dict[str, float] = {}
    for kind, weight in results["l"]["weights"].items():
        other = next(name for name in results["l"]["weights"] if name != kind)
        for sign, band in ((1.0, "high"), (-1.0, "low")):
            rows = world.execute(
                f"""
                select
                    tracked_minutes_wins,
                    exposure_plus7d = '{kind}',
                    route_key || '|' || year_month || '|' || block_6h,
                    iso_year_week
                from mart_flights_at_hub
                where hub_role = 'arrival' and hub_icao in ('AAAA', 'BBBB')
                    and load_band = '{band}' and {clear}
                    and exposure_plus7d not in ('unknown', '{other}')
                order by 3, 4, 1
                """
            ).fetchall()
            direct = estimator.within_cell(*zip(*rows, strict=True))
            assert direct is not None
            expected += sign * weight * direct.beta
            by_kind[kind] = by_kind.get(kind, 0.0) + sign * direct.beta
    placebo = results["placebo_l"]["difference"]
    assert placebo["estimate"] == pytest.approx(expected, abs=1e-9)
    net = variant(results, flights.NET_OF_PLACEBO, "L")
    assert net["estimate"] == pytest.approx(
        results["l"]["difference"]["estimate"] - expected, abs=1e-9
    )
    assert net["se"] > 0
    # Per class: the class difference minus its own placebo difference, and the
    # weighted sum of the two is the row above.
    alone = {
        kind: variant(results, f"{flights.NET_OF_PLACEBO}_{kind}", "L")["estimate"]
        for kind in by_kind
    }
    for row in results["l"]["class_rows"]:
        if row["class"] in alone:
            assert alone[row["class"]] == pytest.approx(
                row["difference"]["estimate"] - by_kind[row["class"]], abs=1e-9
            )
    assert net["estimate"] == pytest.approx(
        sum(results["l"]["weights"][kind] * value for kind, value in alone.items())
    )


def test_the_other_readings_of_l_and_more_draws(results: dict[str, Any]) -> None:
    # Both classes fly on every route here: the two readings change nothing.
    assert results["l"]["difference"]["estimate"] == pytest.approx(
        variant(results, flights.COMMON_ROUTES, "L")["estimate"]
    )
    assert results["l"]["difference"]["estimate"] == pytest.approx(
        variant(results, flights.ALL_ROUTE_WEIGHTS, "L")["estimate"]
    )
    for test, registered in (("P", results["p"]), ("L", results["l"]["difference"])):
        row = variant(results, flights.MORE_DRAWS, test)
        assert row["estimate"] == registered["estimate"]
        assert row["bootstrap_draws"] == registered["bootstrap_draws"] * 10


def test_calendar_variant_reads_its_windows(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    direct = by_rows(
        world,
        POOLED,
        "hub_role = 'arrival' and hub_icao in ('AAAA', 'BBBB') "
        "and year_month between '2019-01' and '2020-02'",
    )
    assert direct is not None
    row = variant(results, "pre_shock_high", "P")
    assert row["estimate"] == pytest.approx(direct.beta, abs=1e-9)
    assert row["n_treated"] == direct.n_treated
    assert row["n_treated"] < results["p"]["n_treated"]  # 2020-03 is busy and outside
    assert variant(results, "calendar_low", "L")["estimable"]


def test_scheme_and_exposure_variants_change_the_treated_side_only(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    for name, column in (
        ("lenient", "exposure_lenient"),
        ("strict", "exposure_strict"),
        ("hour_only", "exposure_hour_only"),
    ):
        direct = by_rows(
            world, f"{column} in ('thunderstorm', 'low_visibility')", STUDY_HIGH
        )
        assert direct is not None
        row = variant(results, name, "P")
        assert row["estimate"] == pytest.approx(direct.beta, abs=1e-9)
        assert row["n_control"] == direct.n_control
    # A quarter of the marginal arrivals count as low visibility when lenient.
    assert (
        variant(results, "lenient", "P")["estimate"]
        < variant(results, "strict", "P")["estimate"]
    )


def test_top25_and_leave_one_out(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    direct = by_rows(world, POOLED, "hub_role = 'arrival' and load_band = 'high'")
    assert direct is not None
    assert variant(results, "top25", "P")["estimate"] == pytest.approx(direct.beta)

    row = variant(results, "leave_one_out", "P")
    assert [item["left_out"] for item in row["by_airport"]] == ["AAAA", "BBBB"]
    only_b = by_rows(
        world,
        POOLED,
        "hub_role = 'arrival' and hub_icao = 'BBBB' and load_band = 'high'",
    )
    assert only_b is not None
    assert row["by_airport"][0]["estimate"] == pytest.approx(only_b.beta)
    estimates = [item["estimate"] for item in row["by_airport"]]
    assert (row["range_lo"], row["range_hi"]) == (min(estimates), max(estimates))
    assert row["holds"]


def test_airports_and_shrinkage(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    rows = {row["icao"]: row for row in results["airports"]}
    assert list(rows) == list(HUBS)
    only_a = by_rows(
        world,
        POOLED,
        "hub_role = 'arrival' and hub_icao = 'AAAA' and load_band = 'high'",
    )
    assert only_a is not None
    assert rows["AAAA"]["penalty"]["estimate"] == pytest.approx(only_a.beta)
    assert (
        rows["AAAA"]["n_arrivals"]
        == world.execute(
            "select count(*) from mart_flights_at_hub "
            "where hub_role = 'arrival' and hub_icao = 'AAAA'"
        ).fetchall()[0][0]
    )
    assert rows["CCCC"]["penalty_shrunk"] is None  # reserve: outside the ranking
    shrunk = inference.shrink(
        [rows[icao]["penalty"]["estimate"] for icao in ("AAAA", "BBBB")],
        [rows[icao]["penalty"]["se"] for icao in ("AAAA", "BBBB")],
    )
    assert rows["BBBB"]["penalty_shrunk"] == pytest.approx(float(shrunk.shrunk[1]))
    assert results["h"]["n_airports"] == 2
    assert rows["AAAA"]["air_day"]["estimable"]


def test_the_day_gaps_of_an_airport_on_the_pooled_classes_alone(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    """Days of snow or strong wind are on neither side, in the air and on the ground."""
    rows = {row["icao"]: row for row in results["airports"]}
    days = "('adverse_thunderstorm', 'adverse_low_visibility')"
    flown = world.execute(
        f"""
        select
            tracked_minutes_wins,
            day_class in {days},
            route_key || '|' || year_month || '|' || block_6h,
            iso_year_week
        from mart_flights_at_hub
        where hub_role = 'arrival' and hub_icao = 'AAAA' and load_band = 'high'
            and (day_class = 'benign' or day_class in {days})
        order by 3, 4, 1
        """
    ).fetchall()
    direct = estimator.within_cell(*zip(*flown, strict=True))
    assert direct is not None
    pooled = rows["AAAA"]["air_day_pooled"]
    assert pooled["estimate"] == pytest.approx(direct.beta, abs=1e-9)
    assert (
        pooled["n_treated"] == direct.n_treated < rows["AAAA"]["air_day"]["n_treated"]
    )

    loaded = official.load_days(world)
    every = official.ground(loaded, PREREG)
    alone = official.ground(loaded, PREREG, ["thunderstorm", "low_visibility"])
    classes = PREREG["weather"]["adverse_classes"]
    assert official.ground(loaded, PREREG, classes) == every
    where = {"scope": "AAAA", "band": "high"}
    (wide,) = [r for r in every if where.items() <= r.items()]
    (narrow,) = [r for r in alone if where.items() <= r.items()]
    assert narrow["n_adverse_days"] < wide["n_adverse_days"]
    on_ground = rows["AAAA"]["ground_day_pooled"]
    assert on_ground["n_adverse_days"] == narrow["n_adverse_days"]


def test_airport_gaps_standardised_by_weather_class(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    rows = {row["icao"]: row for row in results["airports"]}
    weights = results["l"]["weights"]
    expected = 0.0
    for name, weight in weights.items():
        direct = by_rows(
            world,
            f"exposure_primary = '{name}'",
            "hub_role = 'arrival' and hub_icao = 'AAAA' and load_band = 'high'",
        )
        assert direct is not None
        expected += weight * direct.beta
    found = rows["AAAA"]["penalty_standardised"]
    assert found["estimate"] == pytest.approx(expected, abs=1e-9)
    assert found["publishable"] and found["min_class_treated"] >= RULES.min_flights
    # Low visibility costs 4 minutes and a thunderstorm 2 at every airport, so
    # the standardised gap is the weighted mean of the two.
    assert found["estimate"] == pytest.approx(
        4.0 * weights["low_visibility"] + 2.0 * weights["thunderstorm"], abs=0.25
    )
    summary = results["h"]["standardised"]
    assert summary["weights"] == weights
    assert summary["n_airports"] == 2
    assert summary["rank_correlation"] is None  # undefined under three airports
    # Q on the standardised gap: one more reported row, with the same rule.
    stats_rows = {row["variant"]: row for row in results["crossq"]["stats"]}
    assert "class_standardised" in stats_rows
    assert not stats_rows["class_standardised"]["decides"]
    assert stats_rows["class_standardised"]["n_airports"] == 2
    assert results["verdicts"]["q_direction"] == results["crossq"]["direction"]


def test_counts_capture_and_the_cross_airport_question(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    counts = results["counts"]
    assert counts["arrivals"] == sum(
        sum(band.values()) for band in counts["by_band"].values()
    )
    assert counts["by_band"]["high"]["benign_on_adverse_day"] > 0
    assert counts["by_band"]["mid"] == {}  # no study airport has a mid-load month
    assert (
        counts["by_band"]["high"]["control"]
        == world.execute(
            f"select count(*) from mart_flights_at_hub where {STUDY_HIGH} "
            "and exposure_primary = 'benign' and hub_day_adverse_hours = 0"
        ).fetchall()[0][0]
    )

    captured = {row["icao"]: row for row in results["capture"]["airports"]}
    assert captured["AAAA"]["capture_2019"] == pytest.approx(0.6)
    assert captured["AAAA"]["capture_2022"] == pytest.approx(0.9)
    assert captured["AAAA"]["ratio_opensky_raw_2022"] == pytest.approx(1.2)
    assert (
        results["capture"]["k_raw"] == 1
    )  # AAAA; CCCC is above 1 too, as a reserve airport

    assert results["verdicts"]["q"] == "not_assessable"  # two study airports
    assert results["crossq"]["stats"][0]["n_airports"] == 2


def test_results_are_plain_json_and_repeat_exactly(
    world: duckdb.DuckDBPyConnection, results: dict[str, Any]
) -> None:
    first = json.dumps(results, sort_keys=True, allow_nan=False)
    again = json.dumps(
        flights.analyse(world, PREREG, draws=20), sort_keys=True, allow_nan=False
    )
    assert first == again
    assert results["specification"]["bootstrap_draws"] == 20
    assert results["specification"]["seed"] == PREREG["inference"]["seed"]


def test_a_class_that_fails_the_departure_check_leaves_every_estimate() -> None:
    connection = random_world(departure_effect=2.0, n_arrivals=12_000)
    out = flights.analyse(connection, PREREG, draws=10)
    storm = out["eligibility"]["thunderstorm"]
    assert storm["departure"]["estimate"] == pytest.approx(2.0, abs=0.3)
    assert not storm["passes"]["wind"] and not storm["eligible"]
    assert out["eligible_classes"] == ["low_visibility"]

    # One class left: P is the low-visibility gap, L cannot be assessed.
    assert out["p"]["estimate"] == pytest.approx(
        [
            row
            for row in out["gaps"]
            if (row["scope"], row["band"], row["role"])
            == ("low_visibility", "high", "arrival")
        ][0]["estimate"]
    )
    assert out["l"]["classes"] == ["low_visibility"]
    assert not out["l"]["assessable"] and "difference" not in out["l"]
    # Without the weights of L there is no standardised gap and no Q row on it.
    assert not out["airports"][0]["penalty_standardised"]["estimable"]
    assert out["h"]["standardised"]["n_airports"] == 0
    assert "class_standardised" not in {
        row["variant"] for row in out["crossq"]["stats"]
    }
    period = variant(out, flights.PERIOD_DIFFERENCE, "L")
    assert not period["estimable"] and period["reason"] == "l_not_assessable"
    assert out["verdicts"]["p"] == "yes"
    assert out["verdicts"]["l"] == "not_assessable"
    row = variant(out, "lenient", "L")
    assert not row["estimable"] and row["reason"] == "l_not_assessable"
    assert not row["holds"]


def test_no_eligible_class_gives_no_pooled_estimate() -> None:
    connection = random_world(n_arrivals=6_000)
    connection.execute("update mart_airport_day set delay_weather_min = 60")
    out = flights.analyse(connection, PREREG, draws=10)
    assert out["eligible_classes"] == []
    assert out["eligibility"]["low_visibility"]["lift"] == pytest.approx(1.0)
    assert not out["p"]["estimable"]
    assert (out["verdicts"]["p"], out["verdicts"]["p_reason"]) == (
        "inconclusive",
        "no_eligible_class",
    )
    assert out["verdicts"]["l"] == "not_read"
    assert not any(row["holds"] for row in out["variants"])
    # The classes stay published as descriptive.
    assert gap(out, "low_visibility", "high", "arrival")["estimable"]


def test_a_spec_with_an_unknown_setting_is_refused(
    world: duckdb.DuckDBPyConnection,
) -> None:
    with pytest.raises(ValueError, match="unknown settings"):
        flights.spec_setup(
            world, PREREG, {"id": "x", "label": "x", "block_hours": 2}, flights.Sample()
        )


def test_every_registered_spec_is_understood(world: duckdb.DuckDBPyConnection) -> None:
    base = flights.Sample()
    setups = {
        spec.get("id", spec.get("name")): flights.spec_setup(world, PREREG, spec, base)
        for spec in [*PREREG["decision_specs"], *PREREG["reported_specs"]]
        if spec.get("needs", "flights") == "flights"
    }
    assert setups["lenient"][0].exposure == "exposure_lenient"
    assert setups["strict"][0].exposure == "exposure_strict"
    assert setups["hour_only"][0].exposure == "exposure_hour_only"
    assert setups["calendar_window"][1].windows == {
        "high": (201901, 202002),
        "low": (202004, 202103),
    }
    assert setups["day_exposure"][0] == flights.Sample(
        exposure="day_class", control="benign_day"
    )
    assert setups["control_any_benign"][0].control == "any_benign"
    assert len(setups["drop_top1pct_dates"][0].dropped_dates) == math.ceil(
        0.01 * N_DAYS
    )
    assert setups["top25"][2] is False
    assert all(
        study_only for name, (_, _, study_only) in setups.items() if name != "top25"
    )
    # Every other setup is the primary sample: the control never moves.
    assert {setup[0].control for setup in setups.values()} == {
        "benign_clear_day",
        "benign_day",
        "any_benign",
    }


def test_run_writes_the_result_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "analysis").mkdir()
    shutil.copy(
        config.root() / "analysis" / "prereg.toml",
        tmp_path / "analysis" / "prereg.toml",
    )
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    source = random_world(n_arrivals=6_000)
    target = config.paths("demo").database
    target.parent.mkdir(parents=True)
    source.execute(f"attach '{target.as_posix()}' as built")
    for table in (
        "mart_flights_at_hub",
        "dim_airport",
        "mart_weather_coverage",
        "mart_airport_day",
        "mart_airport_month",
        "mart_capture_month",
    ):
        source.execute(f"create table built.main.{table} as select * from {table}")
    source.execute("detach built")
    source.close()

    assert flights.run("demo", 10) == 0
    written = config.paths("demo").analysis / flights.RESULT_FILE
    text = written.read_text(encoding="utf-8")
    results = json.loads(text)
    assert results["specification"]["bootstrap_draws"] == 10
    assert results["verdicts"]["p"] == "yes"
    assert "\r" not in text and text.endswith("\n")
    assert "read_panels" in capsys.readouterr().err
    assert flights.run("demo", 10) == 0
    assert written.read_text(encoding="utf-8") == text
