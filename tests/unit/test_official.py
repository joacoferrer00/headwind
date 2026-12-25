"""Official analyses R, V and G on small in-memory tables, checked by hand."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pytest

from headwind import config
from headwind.analysis import estimator, inference, official

ROOT = Path(__file__).resolve().parents[2]
PREREG = official.load_prereg()
YEARS = (2019, 2020, 2021, 2022)

# The columns of the marts that the official analyses read, typed as in the
# column contract.
TABLES = {
    "int_airports_ranked": """
        icao varchar, airport_name varchar, state_name varchar,
        movements_2019 bigint, days_2019 bigint, min_month_ratio double,
        max_month_ratio double, in_scope boolean, passes_continuity boolean,
        rank_all bigint, rank_eligible bigint, role varchar, reason varchar""",
    "dim_airport": """
        icao varchar, iata varchar, city_label varchar, role varchar""",
    "mart_airport_month": """
        icao varchar, year_month varchar, year integer,
        official_movements bigint, movements_2018 bigint, movements_2019 bigint,
        baseline_year integer, baseline_movements bigint,
        ratio_to_baseline double, load_band varchar""",
    "mart_airport_day": """
        icao varchar, flight_date date, year integer, year_month varchar,
        iso_year_week integer, arrivals integer, delay_total_min integer,
        delay_weather_min integer, day_class varchar, load_band varchar""",
    "mart_weather_coverage": """
        icao varchar, year integer, share_thunderstorm double,
        share_snow_ice double, share_low_visibility double,
        share_strong_wind double, share_marginal double, share_benign double,
        share_unknown double, in_weather_analysis boolean""",
}


@pytest.fixture
def connection() -> Any:
    session = config.connect(None)
    for table, columns in TABLES.items():
        session.execute(f"create table main.{table} ({columns})")
    yield session
    session.close()


def _insert(
    session: duckdb.DuckDBPyConnection, table: str, rows: list[dict[str, Any]]
) -> None:
    for row in rows:
        marks = ", ".join("?" for _ in row)
        session.execute(
            f"insert into main.{table} ({', '.join(row)}) values ({marks})",
            list(row.values()),
        )


def _airports(
    session: duckdb.DuckDBPyConnection,
    roles: dict[str, str],
    outside_weather: tuple[tuple[str, int], ...] = (),
) -> None:
    """Ranked, dimension and coverage rows for airports given in rank order."""
    for rank, (icao, role) in enumerate(roles.items(), start=1):
        selected = role != "none"
        _insert(
            session,
            "int_airports_ranked",
            [
                {
                    "icao": icao,
                    "airport_name": f"{icao} Airport",
                    "state_name": "Testland",
                    "movements_2019": 1000 - rank,
                    "days_2019": 365,
                    "min_month_ratio": 0.9,
                    "max_month_ratio": 1.1,
                    "in_scope": selected,
                    "passes_continuity": True,
                    "rank_all": rank,
                    "rank_eligible": rank if selected else None,
                    "role": role,
                    "reason": "selected" if selected else "out_of_scope",
                }
            ],
        )
        if not selected:
            continue
        _insert(
            session,
            "dim_airport",
            [{"icao": icao, "iata": icao[1:], "city_label": "Town", "role": role}],
        )
        for year in YEARS:
            outside = (icao, year) in outside_weather
            _insert(
                session,
                "mart_weather_coverage",
                [
                    {
                        "icao": icao,
                        "year": year,
                        "share_thunderstorm": 0.01,
                        "share_snow_ice": 0.02,
                        "share_low_visibility": 0.03,
                        "share_strong_wind": 0.04,
                        "share_marginal": 0.2,
                        "share_benign": 0.4 if outside else 0.65,
                        "share_unknown": 0.3 if outside else 0.05,
                        "in_weather_analysis": not outside,
                    }
                ],
            )


def _day(
    icao: str,
    date: str,
    arrivals: int,
    delay: int | None,
    day_class: str = "benign",
    weather: int | None = 0,
    band: str = "high",
) -> dict[str, Any]:
    day = dt.date.fromisoformat(date)
    iso = day.isocalendar()
    return {
        "icao": icao,
        "flight_date": day,
        "year": day.year,
        "year_month": date[:7],
        "iso_year_week": iso.year * 100 + iso.week,
        "arrivals": arrivals,
        "delay_total_min": delay,
        "delay_weather_min": weather,
        "day_class": day_class,
        "load_band": band,
    }


def _months(
    icao: str,
    official_by_year: dict[int, list[int]],
    movements_2018: list[int | None],
    baseline_2018_months: tuple[int, ...] = (),
) -> list[dict[str, Any]]:
    """48 month rows of one airport, with the mart's own derivations."""
    rows = []
    for year in YEARS:
        for month in range(1, 13):
            official_movements = official_by_year[year][month - 1]
            in_2019 = official_by_year[2019][month - 1]
            in_2018 = movements_2018[month - 1]
            baseline_year = 2018 if month in baseline_2018_months else 2019
            baseline = in_2018 if baseline_year == 2018 else in_2019
            assert baseline is not None
            ratio = None if year == 2019 else official_movements / baseline
            if ratio is None or ratio >= 0.8:
                band = "high"
            else:
                band = "low" if ratio < 0.5 else "mid"
            rows.append(
                {
                    "icao": icao,
                    "year_month": f"{year}-{month:02d}",
                    "year": year,
                    "official_movements": official_movements,
                    "movements_2018": in_2018,
                    "movements_2019": in_2019,
                    "baseline_year": baseline_year,
                    "baseline_movements": baseline,
                    "ratio_to_baseline": ratio,
                    "load_band": band,
                }
            )
    return rows


def _by(rows: list[dict[str, Any]], **keys: Any) -> dict[str, Any]:
    found = [row for row in rows if all(row[k] == v for k, v in keys.items())]
    assert len(found) == 1, (keys, len(found))
    return found[0]


# --- R ------------------------------------------------------------------------

# Trough in 2020-04 (tied with 2020-05), back above 0.8 on a trailing window
# in 2021-08. The window that ends in 2020-03 holds two months from before the
# shock and sits at 0.867: it must not count.
SHOCK = {
    2019: [100] * 12,
    2020: [100, 100, 60, 10, 10, 30, 50, 50, 50, 50, 50, 50],
    2021: [70, 70, 70, 70, 70, 70, 90, 90, 90, 90, 90, 90],
    2022: [75] * 12,
}


def test_recovery_summary_by_hand(connection: duckdb.DuckDBPyConnection) -> None:
    _insert(connection, "mart_airport_month", _months("ZZSA", SHOCK, [80] * 12))
    result = official.recovery(connection, PREREG)
    summary = _by(result["summary"], icao="ZZSA")
    assert summary["ratio_2022"] == pytest.approx(0.75)
    assert summary["ratio_2022_vs_2018"] == pytest.approx(75 / 80)
    assert summary["ratio_2022_vs_mean"] == pytest.approx(75 / 90)
    assert summary["trough_month"] == "2020-04"
    assert summary["trough_ratio"] == pytest.approx(0.10)
    # 2021-06 to 2021-08: (70 + 90 + 90) / 300 = 0.833; one month earlier 0.767.
    assert summary["first_month_80"] == "2021-08"


def test_recovery_monthly_rows(connection: duckdb.DuckDBPyConnection) -> None:
    _insert(connection, "mart_airport_month", _months("ZZSB", SHOCK, [80] * 12))
    _insert(connection, "mart_airport_month", _months("ZZSA", SHOCK, [80] * 12))
    monthly = official.recovery(connection, PREREG)["monthly"]
    assert len(monthly) == 2 * 48
    assert [(row["icao"], row["month"]) for row in monthly] == sorted(
        (row["icao"], row["month"]) for row in monthly
    )
    assert set(monthly[0]) == {
        "icao",
        "month",
        "official_movements",
        "baseline_movements",
        "baseline_year",
        "ratio",
        "load_band",
    }
    assert all(row["ratio"] is None for row in monthly if row["month"] < "2020")
    april = _by(monthly, icao="ZZSA", month="2020-04")
    assert april["ratio"] == pytest.approx(0.10)
    assert april["load_band"] == "low"
    assert april["baseline_movements"] == 100


def test_recovery_uses_the_baseline_year_of_each_month(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    """A month with a 2018 baseline enters the annual ratio with its 2018 count."""
    inflated = [100] * 7 + [200, 200, 200] + [100] * 2  # 2019 swollen in Aug to Oct
    official_by_year = {2019: inflated, 2020: [50] * 12, 2021: [60] * 12}
    official_by_year[2022] = [80] * 12
    _insert(
        connection,
        "mart_airport_month",
        _months("ZZSA", official_by_year, [100] * 12, baseline_2018_months=(8, 9, 10)),
    )
    summary = _by(official.recovery(connection, PREREG)["summary"], icao="ZZSA")
    assert summary["ratio_2022"] == pytest.approx(0.8)  # 960 / 1200, not 960 / 1500
    assert summary["ratio_2022_vs_2018"] == pytest.approx(0.8)
    assert summary["ratio_2022_vs_mean"] == pytest.approx(960 / 1350)


def test_recovery_without_a_2018_month_or_a_recovery(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    flat = {2019: [100] * 12, 2020: [40] * 12, 2021: [40] * 12, 2022: [79] * 12}
    _insert(connection, "mart_airport_month", _months("ZZSA", flat, [None] + [90] * 11))
    summary = _by(official.recovery(connection, PREREG)["summary"], icao="ZZSA")
    assert summary["ratio_2022"] == pytest.approx(0.79)
    assert summary["ratio_2022_vs_2018"] is None  # no partial total
    assert summary["ratio_2022_vs_mean"] is None
    assert summary["trough_month"] == "2020-01"  # the earliest of the tied months
    assert summary["first_month_80"] is None


def test_recovered_month_needs_the_registered_level(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    """Exactly 0.8 on the trailing window counts; the window starts at the trough."""
    exact = {
        2019: [100] * 12,
        2020: [100, 100, 20] + [100, 80, 60] + [80] * 6,
        2021: [90] * 12,
        2022: [90] * 12,
    }
    _insert(connection, "mart_airport_month", _months("ZZSA", exact, [100] * 12))
    summary = _by(official.recovery(connection, PREREG)["summary"], icao="ZZSA")
    assert summary["trough_month"] == "2020-03"
    # 2020-03 to 2020-05: (20 + 100 + 80) / 300 = 0.667; 2020-04 to 2020-06 = 0.8.
    assert summary["first_month_80"] == "2020-06"


# --- V ------------------------------------------------------------------------


def _validation_world(session: duckdb.DuckDBPyConnection) -> None:
    _airports(
        session,
        {"ZZSA": "study", "ZZSB": "study", "ZZRA": "reserve"},
        outside_weather=(("ZZSB", 2021),),
    )
    fog, storm = "adverse_low_visibility", "adverse_thunderstorm"
    _insert(
        session,
        "mart_airport_day",
        [
            _day("ZZSA", "2019-01-07", 100, 10),
            _day("ZZSA", "2019-01-08", 100, 50, "marginal", weather=20),
            _day("ZZSA", "2019-01-09", 50, 300, fog, weather=240),
            _day("ZZSA", "2019-01-16", 50, 200, fog, weather=160),
            _day("ZZSA", "2019-02-04", 100, 30, storm, weather=10),
            _day("ZZSA", "2019-02-05", 100, 40, "unknown", weather=10),
            # No arrivals and a blank delay cell: a day of the class, no minutes.
            _day("ZZSA", "2019-03-01", 0, None, "adverse_snow_ice", weather=None),
            _day("ZZSB", "2020-04-06", 20, 100, fog, weather=100, band="low"),
            _day("ZZSB", "2020-04-07", 80, 0, band="low"),
            # Outside the weather analysis (airport-year) and outside the study set.
            _day("ZZSB", "2021-03-01", 1000, 9000, fog, weather=9000, band="mid"),
            _day("ZZRA", "2019-01-09", 500, 5000, fog, weather=5000),
        ],
    )


def test_validation_by_hand(connection: duckdb.DuckDBPyConnection) -> None:
    _validation_world(connection)
    rows = official.validation_classes(official.load_days(connection), PREREG)
    assert [row["class"] for row in rows] == [
        "thunderstorm",
        "snow_ice",
        "low_visibility",
        "strong_wind",
    ]
    # Sample: 600 arrivals and 540 weather-coded minutes.
    fog = _by(rows, **{"class": "low_visibility"})
    assert fog["share_weather_minutes_on_flagged_days"] == pytest.approx(500 / 540)
    assert fog["lift"] == pytest.approx((500 / 540) / (120 / 600))
    assert fog["delay_per_arrival_benign"] == pytest.approx(10 / 180)
    assert fog["delay_per_arrival_marginal"] == pytest.approx(0.5)
    assert fog["delay_per_arrival_adverse"] == pytest.approx(600 / 120)
    assert fog["monotone"] is True
    assert fog["weather_days"] == 3
    assert fog["weather_weeks_high"] == 2  # ISO weeks 2 and 3 of 2019
    assert fog["weather_weeks_low"] == 1

    storm = _by(rows, **{"class": "thunderstorm"})
    assert storm["lift"] == pytest.approx((10 / 540) / (100 / 600))
    assert storm["delay_per_arrival_adverse"] == pytest.approx(0.3)
    assert storm["monotone"] is False  # 0.3 on storm days, 0.5 on marginal days
    assert (storm["weather_days"], storm["weather_weeks_high"]) == (1, 1)
    assert storm["weather_weeks_low"] == 0


def test_validation_of_a_class_without_arrivals(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    _validation_world(connection)
    rows = official.validation_classes(official.load_days(connection), PREREG)
    snow = _by(rows, **{"class": "snow_ice"})
    assert snow["weather_days"] == 1
    assert snow["lift"] is None
    assert snow["delay_per_arrival_adverse"] is None
    assert snow["monotone"] is False
    wind = _by(rows, **{"class": "strong_wind"})
    assert wind["weather_days"] == 0
    assert wind["share_weather_minutes_on_flagged_days"] == 0.0
    assert wind["lift"] is None


def test_monotone_needs_a_strict_rise(connection: duckdb.DuckDBPyConnection) -> None:
    _airports(connection, {"ZZSA": "study"})
    _insert(
        connection,
        "mart_airport_day",
        [
            _day("ZZSA", "2019-01-07", 100, 50),
            _day("ZZSA", "2019-01-08", 100, 50, "marginal"),
            _day("ZZSA", "2019-01-09", 100, 900, "adverse_thunderstorm", weather=900),
        ],
    )
    rows = official.validation_classes(official.load_days(connection), PREREG)
    storm = _by(rows, **{"class": "thunderstorm"})
    assert storm["lift"] == pytest.approx(3.0)
    assert storm["monotone"] is False  # benign equals marginal


def test_coverage_rows(connection: duckdb.DuckDBPyConnection) -> None:
    _validation_world(connection)
    rows = official.weather_coverage(connection)
    assert len(rows) == 3 * 4
    outside = _by(rows, icao="ZZSB", year=2021)
    assert outside["in_weather_analysis"] is False
    assert outside["unknown_share"] == pytest.approx(0.3)
    assert set(outside) == {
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
    }


def test_a_day_with_arrivals_and_no_delay_value_is_refused(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    _airports(connection, {"ZZSA": "study"})
    _insert(connection, "mart_airport_day", [_day("ZZSA", "2019-01-07", 100, None)])
    with pytest.raises(ValueError, match="no delay value"):
        official.load_days(connection)


# --- G ------------------------------------------------------------------------

FOG = "adverse_low_visibility"
WIND = "adverse_strong_wind"

# ZZSA, two contributing cells:
#   2019-01: benign 100 arrivals at 1.0 and 300 at 0.0 (mean 0.25), adverse 200
#            at 7.0. d = 6.75, w = 200 x 400 / 600 = 133.33
#   2019-02: benign 100 at 0.5, adverse 100 at 2.5. d = 2.0, w = 50
#   G = (133.33 x 6.75 + 50 x 2.0) / 183.33 = 1000 / 183.33 = 5.4545
GROUND_ZZSA = [
    _day("ZZSA", "2019-01-07", 100, 100),
    _day("ZZSA", "2019-01-08", 300, 0),
    _day("ZZSA", "2019-01-09", 200, 1400, FOG, weather=1200),
    _day("ZZSA", "2019-01-10", 100, 5000, "marginal"),  # on neither side
    _day("ZZSA", "2019-01-11", 100, 7000, "unknown"),  # on neither side
    _day("ZZSA", "2019-02-04", 100, 50),
    _day("ZZSA", "2019-02-12", 100, 250, WIND, weather=250),
    _day("ZZSA", "2019-03-04", 100, 0),  # a month with one side only
    _day("ZZSA", "2019-03-05", 0, None, FOG, weather=None),  # no arrival, no unit
]
G_ZZSA = 1000 / (200 * 400 / 600 + 50)


def _expanded(days: list[dict[str, Any]]) -> dict[str, np.ndarray]:
    """One row per arrival carrying the delay per arrival of its airport-day."""
    kept = [
        day
        for day in days
        if day["arrivals"] > 0 and (day["day_class"] in (FOG, WIND, "benign"))
    ]
    repeat = [day["arrivals"] for day in kept]
    return {
        "y": np.repeat([d["delay_total_min"] / d["arrivals"] for d in kept], repeat),
        "treated": np.repeat([d["day_class"] != "benign" for d in kept], repeat),
        "cell": np.repeat([f"{d['icao']}|{d['year_month']}" for d in kept], repeat),
        "week": np.repeat([d["iso_year_week"] for d in kept], repeat),
    }


def test_ground_by_hand_and_against_one_row_per_arrival(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    _airports(connection, {"ZZSA": "study"})
    _insert(connection, "mart_airport_day", GROUND_ZZSA)
    rows = official.ground(official.load_days(connection), PREREG)
    row = _by(rows, scope="pooled", band="all")
    assert row["estimate"] == pytest.approx(G_ZZSA)
    assert row["estimate"] == pytest.approx(5.4545, abs=1e-4)

    fit = estimator.within_cell(**_expanded(GROUND_ZZSA))
    assert fit is not None
    interval = inference.fit_interval(fit, PREREG["inference"]["level"])
    assert interval is not None
    assert row["estimate"] == pytest.approx(fit.beta)
    assert row["ci_lo"] == pytest.approx(interval.lo)
    assert row["ci_hi"] == pytest.approx(interval.hi)
    assert row["ci_lo"] < row["estimate"] < row["ci_hi"]

    assert row["n_adverse_days"] == 2
    assert row["n_benign_days"] == 3  # the benign day of March has no adverse day
    assert row["weather_weeks"] == 2
    # A day counts for its arrivals: the units of both sides are published.
    assert (row["n_adverse_arrivals"], row["n_benign_arrivals"]) == (
        fit.n_treated,
        fit.n_control,
    )
    assert row["n_adverse_arrivals"] > row["n_adverse_days"]
    # One observation per day would give another number. January: 7.0 against
    # the mean of 1.0 and 0.0, w = 2/3. February: 2.5 against 0.5, w = 1/2.
    per_day = (2 / 3 * 6.5 + 1 / 2 * 2.0) / (2 / 3 + 1 / 2)
    assert per_day == pytest.approx(4.5714, abs=1e-4)
    assert row["estimate"] != pytest.approx(per_day, abs=0.5)
    # Every day with arrivals: 13,800 minutes over 1,100 arrivals, 6 of 8 days.
    assert row["delay_per_arrival_all_days"] == pytest.approx(13800 / 1100)
    assert row["share_days_with_delay"] == pytest.approx(6 / 8)


def test_ground_rows_by_scope_and_band(connection: duckdb.DuckDBPyConnection) -> None:
    _airports(connection, {"ZZSA": "study"})
    _insert(connection, "mart_airport_day", GROUND_ZZSA)
    rows = official.ground(official.load_days(connection), PREREG)
    assert [(row["scope"], row["band"]) for row in rows] == [
        (scope, band)
        for scope in ("pooled", "ZZSA")
        for band in ("all", "high", "mid", "low")
    ]
    assert _by(rows, scope="ZZSA", band="high") == {
        **_by(rows, scope="pooled", band="all"),
        "scope": "ZZSA",
        "band": "high",
    }
    empty = _by(rows, scope="pooled", band="low")
    assert empty == {
        "scope": "pooled",
        "band": "low",
        "estimate": None,
        "ci_lo": None,
        "ci_hi": None,
        "n_adverse_days": 0,
        "n_benign_days": 0,
        "n_adverse_arrivals": 0,
        "n_benign_arrivals": 0,
        "weather_weeks": 0,
        "delay_per_arrival_all_days": None,
        "share_days_with_delay": None,
    }


def test_ground_pools_study_airports_and_splits_bands(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    _airports(
        connection,
        {"ZZSA": "study", "ZZSB": "study", "ZZRA": "reserve"},
        outside_weather=(("ZZSB", 2021),),
    )
    second = [
        _day("ZZSB", "2020-04-06", 60, 60, band="low"),
        _day("ZZSB", "2020-04-07", 40, 200, FOG, weather=200, band="low"),
        _day("ZZSB", "2020-05-11", 60, 0, band="low"),
        _day("ZZSB", "2020-05-12", 40, 160, FOG, weather=160, band="low"),
    ]
    outside = [
        _day("ZZSB", "2021-03-01", 100, 0, band="mid"),
        _day("ZZSB", "2021-03-02", 100, 9000, FOG, weather=9000, band="mid"),
    ]
    reserve = [
        _day("ZZRA", "2019-01-07", 100, 0),
        _day("ZZRA", "2019-01-08", 100, 9000, FOG, weather=9000),
        _day("ZZRA", "2019-02-04", 100, 0),
        _day("ZZRA", "2019-02-05", 100, 9000, FOG, weather=9000),
    ]
    _insert(connection, "mart_airport_day", GROUND_ZZSA + second + outside + reserve)
    rows = official.ground(official.load_days(connection), PREREG)

    pooled = estimator.within_cell(**_expanded(GROUND_ZZSA + second))
    assert pooled is not None
    assert _by(rows, scope="pooled", band="all")["estimate"] == pytest.approx(
        pooled.beta
    )
    assert _by(rows, scope="pooled", band="all")["weather_weeks"] == 4
    assert _by(rows, scope="pooled", band="high")["estimate"] == pytest.approx(G_ZZSA)
    # ZZSB at low load: d = 4.0 in 2020-04 and 4.0 in 2020-05.
    low = _by(rows, scope="pooled", band="low")
    assert low["estimate"] == pytest.approx(4.0)
    assert (low["n_adverse_days"], low["n_benign_days"]) == (2, 2)
    assert _by(rows, scope="ZZSB", band="all")["estimate"] == pytest.approx(4.0)
    assert _by(rows, scope="ZZRA", band="all")["estimate"] == pytest.approx(90.0)

    # The airport-year outside the weather analysis has no contrast, and its
    # days still count in the plain delay per arrival.
    mid = _by(rows, scope="ZZSB", band="mid")
    assert mid["estimate"] is None
    assert (mid["n_adverse_days"], mid["n_benign_days"]) == (0, 0)
    assert mid["delay_per_arrival_all_days"] == pytest.approx(45.0)
    assert mid["share_days_with_delay"] == pytest.approx(0.5)


def test_ground_estimate_needs_two_weather_weeks_and_enough_arrivals(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    _airports(connection, {"ZZSA": "study", "ZZSB": "study"})
    one_week = [
        _day("ZZSA", "2019-01-07", 100, 0),
        _day("ZZSA", "2019-01-08", 100, 500, FOG, weather=500),
        _day("ZZSA", "2019-01-09", 100, 700, FOG, weather=700),
    ]
    few_arrivals = [  # 29 arrivals on adverse days, one under the minimum
        _day("ZZSB", "2019-01-07", 100, 0),
        _day("ZZSB", "2019-01-08", 14, 70, FOG, weather=70),
        _day("ZZSB", "2019-02-04", 100, 0),
        _day("ZZSB", "2019-02-05", 15, 90, FOG, weather=90),
    ]
    _insert(connection, "mart_airport_day", one_week + few_arrivals)
    rows = official.ground(official.load_days(connection), PREREG)

    single = _by(rows, scope="ZZSA", band="all")
    assert (single["estimate"], single["ci_lo"], single["ci_hi"]) == (None, None, None)
    assert (single["n_adverse_days"], single["weather_weeks"]) == (2, 1)

    few = _by(rows, scope="ZZSB", band="all")
    assert (few["estimate"], few["ci_lo"], few["ci_hi"]) == (None, None, None)
    assert (few["n_adverse_days"], few["weather_weeks"]) == (2, 2)

    assert _by(rows, scope="pooled", band="all")["estimate"] is not None


# --- result files ---------------------------------------------------------------

KEYS = {
    "selection.json": {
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
    },
    "recovery.json:monthly": {
        "icao",
        "month",
        "official_movements",
        "baseline_movements",
        "baseline_year",
        "ratio",
        "load_band",
    },
    "recovery.json:summary": {
        "icao",
        "ratio_2022",
        "ratio_2022_vs_2018",
        "ratio_2022_vs_mean",
        "trough_month",
        "trough_ratio",
        "first_month_80",
    },
    "validation.json:classes": {
        "class",
        "lift",
        "delay_per_arrival_benign",
        "delay_per_arrival_marginal",
        "delay_per_arrival_adverse",
        "monotone",
        "weather_days",
        "weather_weeks_high",
        "weather_weeks_low",
        "share_weather_minutes_on_flagged_days",
    },
    "validation.json:coverage": {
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
    },
    "ground.json": {
        "scope",
        "band",
        "estimate",
        "ci_lo",
        "ci_hi",
        "n_adverse_days",
        "n_benign_days",
        "n_adverse_arrivals",
        "n_benign_arrivals",
        "weather_weeks",
        "delay_per_arrival_all_days",
        "share_days_with_delay",
    },
}


def _world(session: duckdb.DuckDBPyConnection) -> None:
    """A small world with every table the four files read."""
    _airports(session, {"ZZNA": "none", "ZZSA": "study", "ZZRA": "reserve"})
    _insert(session, "mart_airport_month", _months("ZZSA", SHOCK, [80] * 12))
    _insert(session, "mart_airport_month", _months("ZZRA", SHOCK, [None] * 12))
    reserve = [{**day, "icao": "ZZRA"} for day in GROUND_ZZSA]
    _insert(session, "mart_airport_day", GROUND_ZZSA + reserve)


def test_files_hold_the_specified_columns(
    connection: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    _world(connection)
    official.write(official.build(connection, PREREG), tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(official.FILES)
    for key, columns in KEYS.items():
        name, _, section = key.partition(":")
        content = json.loads((tmp_path / name).read_text(encoding="utf-8"))
        rows = content[section] if section else content
        assert rows, key
        assert all(set(row) == columns for row in rows), key

    selection = json.loads((tmp_path / "selection.json").read_text(encoding="utf-8"))
    assert [row["icao"] for row in selection] == ["ZZNA", "ZZSA", "ZZRA"]
    # Outside the airport dimension: no IATA code, the official airport name.
    assert (selection[0]["iata"], selection[0]["city"]) == (None, "ZZNA Airport")
    assert selection[0]["reason"] == "out_of_scope"
    assert (selection[1]["city"], selection[1]["role"]) == ("Town", "study")


def test_files_are_byte_stable_and_rounded(
    connection: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    _world(connection)
    first, second = tmp_path / "first", tmp_path / "second"
    official.write(official.build(connection, PREREG), first)
    official.write(official.build(connection, PREREG), second)
    for name in official.FILES:
        content = (first / name).read_bytes()
        assert content == (second / name).read_bytes()
        text = content.decode("utf-8")
        assert text.endswith("]\n") or text.endswith("}\n")
        assert "\r" not in text and "NaN" not in text and "-0.0" not in text
        assert not re.search(r"\d\.\d{5,}", text), name  # 4 decimals at most
    ground = json.loads((first / "ground.json").read_text(encoding="utf-8"))
    assert _by(ground, scope="pooled", band="all")["estimate"] == 5.4545


def test_render_rounds_and_drops_undefined_numbers() -> None:
    text = official.render([{"b": -0.00001, "a": float("nan"), "c": 2, "d": True}])
    assert text == '[\n{"a": null, "b": 0.0, "c": 2, "d": true}\n]\n'
    assert official.render({"z": [], "a": [{"x": 1.23456}]}) == (
        '{\n"a": [\n{"x": 1.2346}\n],\n"z": []\n}\n'
    )


def test_compare_allows_the_tolerance_and_nothing_else(
    connection: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    _world(connection)
    ours, committed = tmp_path / "ours", tmp_path / "committed"
    payloads = official.build(connection, PREREG)
    official.write(payloads, ours)
    assert official.compare(ours, committed) == 1  # nothing committed

    official.write(payloads, committed)
    assert official.compare(ours, committed) == 0

    path = committed / "ground.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    rows[0]["estimate"] += 5e-7
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert official.compare(ours, committed) == 0

    rows[0]["estimate"] += 1e-4
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert official.compare(ours, committed) == 1

    official.write(payloads, committed)
    path = committed / "selection.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(rows[:-1]), encoding="utf-8")
    assert official.compare(ours, committed) == 1

    official.write(payloads, committed)
    (committed / "validation.json").unlink()
    assert official.compare(ours, committed) == 1


# --- run ------------------------------------------------------------------------


@pytest.fixture
def scratch_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty tree with the registered thresholds, used as the root."""
    (tmp_path / "analysis").mkdir()
    shutil.copy(ROOT / "analysis" / "prereg.toml", tmp_path / "analysis")
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    return tmp_path


def _build_database(tier: str) -> None:
    session = config.connect(tier)
    try:
        for table, columns in TABLES.items():
            session.execute(f"create table main.{table} ({columns})")
        _world(session)
    finally:
        session.close()


def test_run_writes_the_official_result_files_and_checks_them(
    scratch_root: Path,
) -> None:
    assert official.run(tier="official", check=False) == 1  # no database yet
    _build_database("official")
    assert official.run(tier="official", check=False) == 0
    written = scratch_root / "data" / "official" / "site_data"
    assert sorted(path.name for path in written.iterdir()) == sorted(official.FILES)
    first = {name: (written / name).read_bytes() for name in official.FILES}

    assert official.run(tier="official", check=True) == 1  # nothing committed
    shutil.copytree(written, scratch_root / "site" / "data")
    assert official.run(tier="official", check=True) == 0
    assert first == {name: (written / name).read_bytes() for name in official.FILES}


def test_run_leaves_the_demo_files_with_the_analysis_results(
    scratch_root: Path,
) -> None:
    _build_database("demo")
    assert official.run(tier="demo", check=False) == 0
    written = scratch_root / "data" / "demo" / "analysis" / "official"
    assert sorted(path.name for path in written.iterdir()) == sorted(official.FILES)
    assert not (scratch_root / "data" / "demo" / "site_data").exists()
