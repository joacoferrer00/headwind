"""The seeded synthetic world of the demo tier, written in the raw source formats.

``headwind synth`` writes, under the demo data root, the same files the real
tiers read: 48 monthly flight lists, yearly airport traffic and arrival delay
files, one METAR file per airport with flights, one airports file, and the
source lock that lists them. Column names and order come from ``schemas.py``.

Every airport, aircraft and flight in these files is invented. Airport codes
start with ``ZZ``. The world carries known answers (the constants below), so the
pipeline and the analysis can be tested against values that were planted on
purpose, and a set of edge cases that the real files are known to contain.

How the world is built, in order:

1. Official daily movements per airport, 2018 to 2022, from a 2019 level, a
   season, a weekday pattern and a recovery path. The load band of every
   airport-month follows from these counts.
2. Hourly weather per airport, 2019 to 2022. Each day draws one type (fog,
   thunderstorm, strong wind, snow, marginal, benign) with a probability that
   depends on the load band of the month, which is what skews the mix of
   weather classes between bands. Hours become METAR reports at minutes 20
   and 50.
3. Flights. Each airport-day gets a share (the capture ratio) of its official
   arrivals and departures. The tracked time of an arrival is its route base
   time plus a route, month and 6-hour block term, plus the planted weather
   effect of the worst hour class over the hour of last contact and the hour
   before, plus a rare holding pattern and noise. Departures carry no weather
   effect.
4. Arrival delay minutes per airport-day: a base process plus a fixed number of
   minutes per arrival on days classed as adverse.

The output is a pure function of the seed. Compressed files are written with a
zero modification time.
"""

from __future__ import annotations

import bz2
import datetime as dt
import gzip
import hashlib
import os
import time
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Final

import numpy as np
from numpy.typing import NDArray

from headwind import config, schemas
from headwind.ingest import manifest

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]

DEFAULT_SEED: Final = 7

# --- calendar ----------------------------------------------------------------

FIRST_DAY: Final = dt.date(2019, 1, 1)
LAST_DAY: Final = dt.date(2022, 12, 31)
N_DAYS: Final = (LAST_DAY - FIRST_DAY).days + 1  # 1,461
N_HOURS: Final = N_DAYS * 24  # 35,064
N_MONTHS: Final = 48
OFFICIAL_FIRST_DAY: Final = dt.date(2018, 1, 1)
OFFICIAL_OFFSET: Final = (FIRST_DAY - OFFICIAL_FIRST_DAY).days  # 365
N_OFFICIAL_DAYS: Final = (LAST_DAY - OFFICIAL_FIRST_DAY).days + 1  # 1,826
MONTH_ABBREVIATIONS: Final = (
    "JAN",
    "FEB",
    "MAR",
    "APR",
    "MAY",
    "JUN",
    "JUL",
    "AUG",
    "SEP",
    "OCT",
    "NOV",
    "DEC",
)

# --- airports ----------------------------------------------------------------


@dataclass(frozen=True)
class Airport:
    """One invented airport, as it appears in the airports file."""

    icao: str
    iata: str
    city: str
    iso_country: str
    latitude: float
    longitude: float
    elevation_ft: int
    kind: str = "medium_airport"


@dataclass(frozen=True)
class Hub:
    """An airport that reports official movements."""

    airport: Airport
    state: str  # STATE_NAME as EUROCONTROL writes it
    daily_2019: float  # mean official movements per day in 2019
    recovery_exponent: float  # applied to RECOVERY_BASE from 2020 on
    operator_counts: bool = False  # fills the three ``_2`` columns


def _hub(
    icao: str,
    city: str,
    state: str,
    iso: str,
    lat: float,
    lon: float,
    elevation_ft: int,
    daily_2019: float,
    exponent: float,
    operator_counts: bool = False,
) -> Hub:
    airport = Airport(
        icao, "Z" + icao[2:], city, iso, lat, lon, elevation_ft, "large_airport"
    )
    return Hub(airport, state, daily_2019, exponent, operator_counts)


# The first eight have flights and METAR reports. Their 2019 movements rank
# them AA, AB, AD, AE, AF, AG (study), AC, AH (reserve), which differs from the
# alphabetical order. ZZAI and ZZAJ rank 9 and 10 (no role). ZZAX is the
# largest and lies in a state outside the scope. ZZAY is in scope and would
# rank second by movements. It starts reporting on 2019-04-01 and fails the
# continuity guard (275 days, three empty months).
HUBS: Final[tuple[Hub, ...]] = (
    _hub("ZZAA", "Aldermoor", "Germany", "DE", 50.10, 8.60, 364, 36.0, 1.00, True),
    _hub("ZZAB", "Brenwick", "France", "FR", 48.90, 2.50, 392, 33.0, 0.35),
    _hub("ZZAC", "Corvane", "Austria", "AT", 48.10, 16.50, 600, 21.0, 1.00),
    _hub("ZZAD", "Dunhallow", "Spain", "ES", 40.50, -3.60, 1998, 30.0, 0.80, True),
    _hub("ZZAE", "Eastmere", "Italy", "IT", 41.80, 12.20, 14, 28.0, 1.00),
    _hub("ZZAF", "Farrowby", "Netherlands", "NL", 52.30, 4.80, -11, 26.0, 1.30),
    _hub("ZZAG", "Glenmarsh", "Switzerland", "CH", 47.50, 8.50, 1416, 24.0, 1.80),
    _hub("ZZAH", "Holmsund", "United Kingdom", "GB", 51.50, -0.50, 83, 19.0, 1.30),
    _hub("ZZAI", "Islemoor", "Ireland", "IE", 53.40, -6.30, 242, 15.0, 1.10),
    _hub("ZZAJ", "Jarnholt", "Denmark", "DK", 55.60, 12.70, 17, 13.0, 0.90),
    _hub("ZZAX", "Xanthor", "Türkiye", "TR", 41.30, 28.70, 325, 50.0, 0.70),
    _hub("ZZAY", "Yarrowick", "Portugal", "PT", 38.80, -9.10, 374, 45.0, 1.00),
)
N_FLIGHT_HUBS: Final = 8
FLIGHT_HUBS: Final = HUBS[:N_FLIGHT_HUBS]
HUB_INDEX: Final = {hub.airport.icao: i for i, hub in enumerate(HUBS)}

EXPECTED_STUDY: Final = ("ZZAA", "ZZAB", "ZZAD", "ZZAE", "ZZAF", "ZZAG")
EXPECTED_RESERVE: Final = ("ZZAC", "ZZAH")
OUT_OF_SCOPE_HUB: Final = "ZZAX"
LATE_OPENING_HUB: Final = "ZZAY"
LATE_OPENING_FIRST_DAY: Final = dt.date(2019, 4, 1)

SPOKES: Final[tuple[Airport, ...]] = (
    Airport("ZZBA", "ZBA", "Ashcombe", "DE", 53.60, 10.00, 53),
    Airport("ZZBB", "ZBB", "Birchfold", "FR", 43.60, 1.40, 499),
    Airport("ZZBC", "ZBC", "Calderwick", "ES", 37.40, -5.90, 112),
    Airport("ZZBD", "ZBD", "Dellmoor", "IT", 45.60, 8.70, 768),
    Airport("ZZBE", "ZBE", "Elmstead", "PL", 52.20, 20.90, 361),
    Airport("ZZBF", "ZBF", "Fenhollow", "SE", 59.60, 17.90, 137),
    Airport("ZZBG", "ZBG", "Garrowby", "GR", 37.90, 23.90, 308),
    Airport("ZZBH", "ZBH", "Hartsmere", "GB", 55.90, -3.40, 135),
)
LONG_HAUL: Final[tuple[Airport, ...]] = (
    Airport("ZZCA", "ZCA", "Carrowmere", "US", 40.60, -73.80, 13, "large_airport"),
    Airport("ZZCB", "ZCB", "Coldharbour", "SG", 1.35, 103.99, 22, "large_airport"),
)
OTHER_AIRPORTS: Final[tuple[Airport, ...]] = (
    Airport("ZZ01", "", "Aldermoor", "DE", 50.05, 8.55, 380, "heliport"),
    Airport("ZZ02", "", "Brenwick", "FR", 48.95, 2.45, 410, "closed"),
)
AIRPORTS: Final[tuple[Airport, ...]] = (
    *(hub.airport for hub in HUBS),
    *SPOKES,
    *LONG_HAUL,
    *OTHER_AIRPORTS,
)
AIRPORT_INDEX: Final = {airport.icao: i for i, airport in enumerate(AIRPORTS)}
CONTINENT: Final = {"US": "NA", "SG": "AS"}

# --- planted truths: official counts -----------------------------------------

# Official movements over the same month of 2019, 2020-01 to 2022-12, before
# the airport's exponent. An exponent under 1 recovers faster, over 1 slower.
RECOVERY_BASE: Final[tuple[float, ...]] = (
    *(1.00, 0.97, 0.62, 0.11, 0.16, 0.26, 0.40, 0.45, 0.40, 0.38, 0.30, 0.33),
    *(0.28, 0.27, 0.33, 0.40, 0.45, 0.565, 0.63, 0.72, 0.72, 0.72, 0.71, 0.70),
    *(0.64, 0.71, 0.73, 0.73, 0.86, 0.92, 0.93, 0.93, 0.92, 0.86, 0.73, 0.72),
)
RATIO_2018: Final = 0.97
SEASON: Final = (0.86, 0.88, 0.95, 1.00, 1.05, 1.10, 1.13, 1.12, 1.08, 1.02, 0.92, 0.89)
WEEKDAY: Final = (1.02, 0.98, 1.00, 1.03, 1.06, 0.93, 0.98)  # Monday first
HIGH_LOAD_RATIO: Final = 0.80
LOW_LOAD_RATIO: Final = 0.50
BANDS: Final = ("high", "mid", "low")

# Sum of 2022 official movements over sum of 2019, made exact on the integers.
EXACT_RECOVERY_HUB: Final = "ZZAA"
EXACT_RECOVERY_2022: Final = (4, 5)  # 0.80

# Airport with no official rows while it is closed, and no flights either.
CLOSURE_HUB: Final = "ZZAH"
CLOSURE_FIRST_DAY: Final = dt.date(2020, 4, 6)
CLOSURE_LAST_DAY: Final = dt.date(2020, 4, 26)

# --- planted truths: capture -------------------------------------------------

# Flights in the files over official movements, per airport-day.
CAPTURE: Final = 0.90
CAPTURE_STEP_HUB: Final = "ZZAB"
CAPTURE_STEP_EARLY: Final = 0.55  # 2019-01 to 2019-03
CAPTURE_STEP_FIRST_FULL_DAY: Final = dt.date(2019, 4, 1)

# The last day of this month is missing from its flight file, as in the real
# record, where the May 2021 file ends on the 30th.
GAP_DAY: Final = dt.date(2021, 5, 31)
# Every day without a flight row, equal to the days listed for the flight source
# in the seed headwind_dbt/seeds/known_source_gaps.csv. The real record also
# misses two days in the middle of a month; ingest refuses a listed day that
# holds rows, so the synthetic world leaves out the same three days.
GAP_DAYS: Final = (dt.date(2021, 3, 14), GAP_DAY, dt.date(2021, 11, 23))

# --- planted truths: weather -------------------------------------------------

# Hour classes, ordered from mildest to worst. UNKNOWN marks an hour without a
# report.
BENIGN: Final = 0
MARGINAL: Final = 1
STRONG_WIND: Final = 2
LOW_VISIBILITY: Final = 3
SNOW_ICE: Final = 4
THUNDERSTORM: Final = 5
UNKNOWN: Final = -1
CLASS_NAMES: Final = (
    "benign",
    "marginal",
    "strong_wind",
    "low_visibility",
    "snow_ice",
    "thunderstorm",
)

# Probability that a day is a fog day or a thunderstorm day, by the load band
# of the airport-month. This is the class-mix skew: fog dominates the treated
# arrivals at high load, thunderstorms dominate at low load.
EVENT_DAY_PROBABILITY: Final[dict[str, tuple[float, float]]] = {
    "high": (0.100, 0.027),
    "mid": (0.080, 0.085),
    "low": (0.085, 0.360),
}
WIND_DAY_PROBABILITY: Final = 0.008
# Share of the remaining days that carry a long run of marginal hours.
MARGINAL_DAY_SHARE: Final = 0.55
STRAY_MARGINAL_HOUR_PROBABILITY: Final = 0.10

# Snow is placed by hand on two airports so that the class has fewer than 20
# treated weeks at high load: nine distinct ISO weeks in the winters of 2019
# and early 2020, a few more in the low-load winter and in 2022.
SNOW_DAYS: Final[dict[str, tuple[str, ...]]] = {
    "ZZAF": (
        *("2019-01-10", "2019-01-23", "2019-02-05", "2019-12-12", "2020-01-15"),
        *("2020-02-04", "2020-12-03", "2021-01-12", "2021-02-09", "2022-01-18"),
    ),
    "ZZAG": (
        *("2019-01-11", "2019-02-14", "2019-12-20", "2020-01-28", "2020-12-15"),
        *("2021-01-20", "2022-12-13"),
    ),
}

# The composition trap. At this airport fog sits in the early hours, when the
# long-haul arrivals land, and no weather class changes the time in the air.
TRAP_HUB: Final = "ZZAC"
TRAP_EVENT_DAY_PROBABILITY: Final = (0.150, 0.030)

# A station with four days without any report, and the share of single hours
# without a report at every station.
METAR_GAP_STATION: Final = "ZZAE"
METAR_GAP_FIRST_DAY: Final = dt.date(2021, 2, 10)
METAR_GAP_LAST_DAY: Final = dt.date(2021, 2, 13)
MISSING_HOUR_PROBABILITY: Final = 0.0015

# The day class window of the analysis plan, 05:00 to 21:59 UTC.
DAY_WINDOW: Final = (5, 22)

# --- planted truths: time in the air -----------------------------------------

# Extra minutes of an arrival by its exposure class (the worst known hour class
# over the hour of last contact and the hour before) and by the load band of
# the airport-month. Zero for every class at TRAP_HUB, and for departures.
AIR_EFFECT_MINUTES: Final[dict[str, dict[str, float]]] = {
    "benign": {"high": 0.0, "mid": 0.0, "low": 0.0},
    "marginal": {"high": 1.0, "mid": 1.0, "low": 1.0},
    "strong_wind": {"high": 0.0, "mid": 0.0, "low": 0.0},
    "low_visibility": {"high": 4.0, "mid": 2.5, "low": 1.0},
    "snow_ice": {"high": 3.0, "mid": 3.0, "low": 3.0},
    "thunderstorm": {"high": 2.0, "mid": 2.0, "low": 2.0},
}
NOISE_SD_MINUTES: Final = 0.5
# A route, month and block term, constant inside one analysis cell.
ROUTE_MONTH_RANGE_MINUTES: Final = 0.6
ROUTE_BLOCK_RANGE_MINUTES: Final = 0.4
# A holding pattern, independent of weather and more frequent when the airport
# is busy. Over a whole route it covers a little more than 1% of the flights,
# which keeps the route's 99th percentile above the planted effects, so
# winsorising does not clip them.
HOLD_PROBABILITY: Final[dict[str, float]] = {"high": 0.019, "mid": 0.004, "low": 0.0}
HOLD_MINUTES: Final = (6.0, 7.0)

# --- planted truths: ground delay --------------------------------------------

# Extra arrival delay minutes per arrival on a day classed as adverse.
GROUND_DELAY_MINUTES_PER_ARRIVAL: Final = 6
BASE_DELAY_PROBABILITY: Final = 0.25  # other days are unregulated: blank cells
BASE_DELAY_RATE: Final = (0.5, 1.5)  # minutes per arrival, non-weather causes
MARGINAL_DELAY_PROBABILITY: Final = 0.30
MARGINAL_DELAY_RATE: Final = (1.0, 3.0)  # minutes per arrival, weather coded
SNOW_DEICING_SHARE: Final = 0.4  # of the weather minutes, coded D on snow days

# --- forced edge cases -------------------------------------------------------

EMPTY_ORIGIN_SHARE: Final = 0.03  # of arrivals
EMPTY_DESTINATION_SHARE: Final = 0.03  # of departures
SELF_LOOP_SHARE: Final = 0.003  # of arrivals
HIGH_FIRST_ALTITUDE_SHARE: Final = 0.05
HIGH_LAST_ALTITUDE_SHARE: Final = 0.03
MISSING_LAST_ALTITUDE_SHARE: Final = 0.005
BACKGROUND_SHARE: Final = 0.04  # rows that touch no airport with flights
N_SHORTER_DUPLICATES: Final = 150  # same key, an earlier last contact
N_EXACT_DUPLICATES: Final = 60  # same key and times, another first position

# --- flight structure --------------------------------------------------------

# Hourly weights of the event at the airport (last contact of an arrival, first
# contact of a departure): a morning wave and an afternoon wave.
STANDARD_HOURS: Final = (
    *(1, 1, 1, 1, 1, 3),
    *(9, 9, 9, 9, 4, 4),
    *(4, 5, 9, 9, 9, 9),
    *(9, 4, 4, 4, 2, 2),
)
LONG_HAUL_ARRIVAL_HOURS: Final = (0, 0, 0, 2, 3, 3, 2, *(0,) * 17)
LONG_HAUL_DEPARTURE_HOURS: Final = (*(0,) * 9, 2, 3, 3, 2, *(0,) * 11)
SPOKE_WEIGHTS: Final = (0.40, 0.35, 0.25)
HUB_PAIR_WEIGHT: Final = 0.15
HUB_PAIRS: Final = (("ZZAD", "ZZAE"),)
TRAP_LONG_HAUL_WEIGHTS: Final = (0.11, 0.09)
SHORT_HAUL_BASE_MINUTES: Final = (50.0, 170.0)
LONG_HAUL_BASE_MINUTES: Final = (540.0, 620.0)

SYNTHETIC_URL: Final = "synthetic:seed={seed}"


# --- small helpers -----------------------------------------------------------


def _day_index(day: dt.date) -> int:
    return (day - FIRST_DAY).days


def _calendar() -> tuple[IntArray, IntArray, IntArray, IntArray]:
    """Year, month (0 to 11), weekday (Monday 0) and month index of 2019-01 per
    official day, 2018-01-01 to 2022-12-31. The month index is negative in 2018."""
    days = np.arange(
        np.datetime64(OFFICIAL_FIRST_DAY),
        np.datetime64(LAST_DAY) + 1,
        dtype="datetime64[D]",
    )
    months = days.astype("datetime64[M]").astype(np.int64)
    year = months // 12 + 1970
    month = months % 12
    weekday = (days.astype(np.int64) + 3) % 7
    month_index = (year - 2019) * 12 + month
    return year, month, weekday, month_index


# --- step 1: official counts -------------------------------------------------


@dataclass
class Official:
    """Daily official counts per hub, 2018 to 2022, and what follows from them."""

    arrivals: IntArray  # (hubs, official days)
    departures: IntArray
    present: NDArray[np.bool_]  # False where the file has no row
    band: IntArray  # (hubs, 48 months): 0 high, 1 mid, 2 low
    ratio: FloatArray  # (hubs, 48 months), movements over the same month of 2019


def _official(rng: np.random.Generator) -> Official:
    year, month, weekday, month_index = _calendar()
    season = np.asarray(SEASON)[month] * np.asarray(WEEKDAY)[weekday]
    base = np.asarray(RECOVERY_BASE)
    arrivals = np.zeros((len(HUBS), N_OFFICIAL_DAYS), dtype=np.int64)
    departures = np.zeros_like(arrivals)
    present = np.ones(arrivals.shape, dtype=np.bool_)
    for h, hub in enumerate(HUBS):
        ratio = np.where(
            year == 2018,
            RATIO_2018,
            np.where(
                year == 2019,
                1.0,
                base[np.clip(month_index - 12, 0, len(base) - 1)]
                ** hub.recovery_exponent,
            ),
        )
        target = hub.daily_2019 / 2 * season * ratio
        arrivals[h] = np.rint(target * rng.uniform(0.94, 1.06, N_OFFICIAL_DAYS))
        departures[h] = np.rint(target * rng.uniform(0.94, 1.06, N_OFFICIAL_DAYS))

    late = HUB_INDEX[LATE_OPENING_HUB]
    opening = (LATE_OPENING_FIRST_DAY - OFFICIAL_FIRST_DAY).days
    present[late, :opening] = False
    closed = HUB_INDEX[CLOSURE_HUB]
    first = (CLOSURE_FIRST_DAY - OFFICIAL_FIRST_DAY).days
    last = (CLOSURE_LAST_DAY - OFFICIAL_FIRST_DAY).days
    present[closed, first : last + 1] = False
    arrivals[~present] = 0
    departures[~present] = 0

    _make_recovery_exact(arrivals, departures, year)

    movements = arrivals + departures
    in_study_years = month_index >= 0
    monthly = np.stack(
        [
            np.bincount(
                month_index[in_study_years],
                weights=movements[h, in_study_years],
                minlength=N_MONTHS,
            )
            for h in range(len(HUBS))
        ]
    )
    baseline = np.tile(monthly[:, :12], 4)
    ratio_month = monthly / np.maximum(baseline, 1)
    band = np.where(
        ratio_month >= HIGH_LOAD_RATIO, 0, np.where(ratio_month < LOW_LOAD_RATIO, 2, 1)
    )
    band[:, :12] = 0
    return Official(arrivals, departures, present, band.astype(np.int64), ratio_month)


def _make_recovery_exact(
    arrivals: IntArray, departures: IntArray, year: IntArray
) -> None:
    """Move single movements at one airport until 2022 over 2019 is exactly 4 / 5."""
    h = HUB_INDEX[EXACT_RECOVERY_HUB]
    numerator, denominator = EXACT_RECOVERY_2022
    days_2019 = np.flatnonzero(year == 2019)
    days_2022 = np.flatnonzero(year == 2022)
    total_2019 = int((arrivals[h, days_2019] + departures[h, days_2019]).sum())
    shortfall = -total_2019 % denominator
    departures[h, days_2019[100 : 100 + shortfall]] += 1
    total_2019 += shortfall
    total_2022 = int((arrivals[h, days_2022] + departures[h, days_2022]).sum())
    delta = total_2019 * numerator // denominator - total_2022
    step = 1 if delta > 0 else -1
    for k in range(abs(delta)):
        day = days_2022[(k * 7) % len(days_2022)]
        column = arrivals if k % 2 == 0 else departures
        column[h, day] += step


# --- step 2: weather ---------------------------------------------------------


@dataclass(frozen=True)
class Report:
    """What one METAR report says, and the hour class it produces."""

    vsby: str
    wxcodes: str
    gust: str
    rank: int
    sknt: int = 0  # 0 draws a calm value per report


# Index 0 is the benign report. Visibility is in statute miles: 0.12, 0.25 and
# 0.50 miles are 200, 400 and 800 m, 0.75 is 1,200 m, 1.50 is 2,400 m.
REPORTS: Final[tuple[Report, ...]] = (
    Report("6.21", "M", "M", BENIGN),
    # marginal, 1 to 9
    Report("4.00", "RA", "M", MARGINAL),
    Report("6.21", "-RA", "M", MARGINAL),
    Report("3.00", "BR", "M", MARGINAL),
    Report("4.00", "M", "M", MARGINAL),
    Report("6.21", "M", "28.00", MARGINAL, 16),
    Report("6.21", "-DZ", "M", MARGINAL),
    Report("6.21", "VCTS", "M", MARGINAL),
    Report("3.00", "-SN", "M", MARGINAL),
    Report("1.50", "BR", "M", MARGINAL),
    # low visibility, 10 to 13
    Report("0.12", "FG", "M", LOW_VISIBILITY),
    Report("0.25", "FG", "M", LOW_VISIBILITY),
    Report("0.50", "FG", "M", LOW_VISIBILITY),
    Report("0.75", "BR", "M", LOW_VISIBILITY),
    # thunderstorm, 14 to 16
    Report("5.00", "TSRA", "22.00", THUNDERSTORM, 12),
    Report("3.00", "+TSRA", "30.00", THUNDERSTORM, 15),
    Report("6.21", "TS", "M", THUNDERSTORM),
    # snow and ice, 17 to 21
    Report("0.75", "SN", "M", SNOW_ICE),
    Report("0.50", "+SN", "M", SNOW_ICE),
    Report("1.50", "SHSN", "M", SNOW_ICE),
    Report("2.00", "FZRA", "M", SNOW_ICE),
    Report("3.00", "-FZDZ", "M", SNOW_ICE),
    # strong wind, 22 to 24
    Report("6.21", "M", "38.00", STRONG_WIND, 22),
    Report("6.21", "M", "45.00", STRONG_WIND, 27),
    Report("6.21", "M", "M", STRONG_WIND, 26),
)
R_BENIGN: Final = 0
R_RAIN: Final = 1
R_LIGHT_RAIN: Final = 2
R_MIST: Final = 3
R_GUSTY: Final = 5
R_VICINITY_STORM: Final = 7
R_LIGHT_SNOW: Final = 8
MARGINAL_REPORTS: Final = (1, 2, 3, 4, 5, 6, 7, 8, 9)
MARGINAL_WEIGHTS: Final = (0.22, 0.25, 0.18, 0.10, 0.10, 0.08, 0.02, 0.03, 0.02)
FOG_REPORTS: Final = (10, 11, 12, 13)
FOG_WEIGHTS: Final = (0.25, 0.35, 0.20, 0.20)
STORM_REPORTS: Final = (14, 15, 16)
SNOW_REPORTS: Final = (17, 18, 19, 20, 21)
WIND_REPORTS: Final = (22, 23, 24)
# The milder report that can share an hour with an adverse one.
MILDER_SHARE_ADVERSE: Final = 0.4
MILDER_SHARE_MARGINAL: Final = 0.3
SINGLE_REPORT_SHARE: Final = 0.01


@dataclass
class Weather:
    """Hourly weather of the airports with flights, 2019 to 2022."""

    rank: NDArray[np.int8]  # (hubs, hours): hour class, UNKNOWN without a report
    worst: NDArray[np.int8]  # index into REPORTS of the worst report of the hour
    other: NDArray[np.int8]  # the second report of the hour
    worst_first: NDArray[np.bool_]  # the worst report is the one at minute 20
    drop: NDArray[np.int8]  # 0 both reports, 1 or 2 only one of them
    calm_wind: NDArray[np.int8]  # (hubs, 2, hours): knots, per report
    day_class: NDArray[np.int8]  # (hubs, days), see DAY_CLASS_NAMES
    adverse_hours: IntArray  # (hubs, days), over the whole UTC day


DAY_CLASS_NAMES: Final = (
    "benign",
    "marginal",
    "unknown",
    "adverse_strong_wind",
    "adverse_low_visibility",
    "adverse_snow_ice",
    "adverse_thunderstorm",
)
DAY_BENIGN: Final = 0
DAY_MARGINAL: Final = 1
DAY_UNKNOWN: Final = 2
DAY_FIRST_ADVERSE: Final = 3
DAY_SNOW: Final = 5


def _weather(rng: np.random.Generator, band: IntArray) -> Weather:
    days = np.arange(
        np.datetime64(FIRST_DAY), np.datetime64(LAST_DAY) + 1, dtype="datetime64[D]"
    )
    month_index = days.astype("datetime64[M]").astype(np.int64) - (2019 - 1970) * 12
    winter = np.isin(month_index % 12, (11, 0, 1))
    worst = np.zeros((N_FLIGHT_HUBS, N_HOURS), dtype=np.int8)
    reports_rank = np.asarray([report.rank for report in REPORTS], dtype=np.int8)
    marginal_weights = np.asarray(MARGINAL_WEIGHTS)
    fog_weights = np.asarray(FOG_WEIGHTS)

    for h, hub in enumerate(FLIGHT_HUBS):
        icao = hub.airport.icao
        trap = icao == TRAP_HUB
        snow = {
            _day_index(dt.date.fromisoformat(day)) for day in SNOW_DAYS.get(icao, ())
        }
        draw = rng.random(N_DAYS)
        for d in range(N_DAYS):
            hours = worst[h, d * 24 : (d + 1) * 24]
            fog, storm = (
                TRAP_EVENT_DAY_PROBABILITY
                if trap
                else EVENT_DAY_PROBABILITY[BANDS[band[h, month_index[d]]]]
            )
            events = fog + storm + WIND_DAY_PROBABILITY
            x = draw[d]
            if d in snow:
                start = int(rng.integers(8, 13))
                length = int(rng.integers(3, 6))
                hours[start : start + length] = rng.choice(SNOW_REPORTS, size=length)
                hours[start - 1] = R_LIGHT_SNOW
                hours[start + length] = R_LIGHT_SNOW
            elif x < fog:
                if trap:
                    start, end = int(rng.integers(3, 5)), int(rng.integers(6, 8))
                else:
                    start = int(rng.integers(5, 8))
                    end = start + int(rng.integers(2, 5)) - 1
                length = end - start + 1
                hours[start : end + 1] = rng.choice(
                    FOG_REPORTS, size=length, p=fog_weights
                )
                if rng.random() < 0.5:
                    hours[start - 1] = R_MIST
                if rng.random() < 0.5:
                    hours[end + 1] = R_MIST
            elif x < fog + storm:
                start = int(rng.integers(13, 17))
                length = int(rng.integers(2, 4))
                hours[start : start + length] = rng.choice(STORM_REPORTS, size=length)
                if rng.random() < 0.3:
                    hours[start - 1] = R_VICINITY_STORM
                if rng.random() < 0.5:
                    hours[start + length] = R_RAIN
            elif x < events:
                start = int(rng.integers(8, 15))
                length = int(rng.integers(2, 6))
                hours[start - 2 : start + length + 2] = R_GUSTY
                hours[start : start + length] = rng.choice(WIND_REPORTS, size=length)
            elif x < events + (1 - events) * MARGINAL_DAY_SHARE:
                start = int(rng.integers(0, 6))
                length = int(rng.integers(14, 19))
                kinds = rng.choice(MARGINAL_REPORTS, size=length, p=marginal_weights)
                if not winter[d]:
                    kinds[kinds == R_LIGHT_SNOW] = R_LIGHT_RAIN
                hours[start : start + length] = kinds
            elif rng.random() < STRAY_MARGINAL_HOUR_PROBABILITY:
                hours[int(rng.integers(0, 24))] = R_LIGHT_RAIN

    rank = reports_rank[worst]
    # The second report of an hour is the same as the worst one, or milder.
    other = worst.copy()
    mild = rng.random(worst.shape)
    milder_of_adverse = np.asarray(
        [
            {
                LOW_VISIBILITY: R_MIST,
                THUNDERSTORM: R_RAIN,
                SNOW_ICE: R_LIGHT_SNOW,
                STRONG_WIND: R_GUSTY,
            }.get(report.rank, R_BENIGN)
            for report in REPORTS
        ],
        dtype=np.int8,
    )
    adverse = rank >= STRONG_WIND
    swap = adverse & (mild < MILDER_SHARE_ADVERSE)
    other[swap] = milder_of_adverse[worst[swap]]
    other[(rank == MARGINAL) & (mild < MILDER_SHARE_MARGINAL)] = R_BENIGN
    worst_first = rng.random(worst.shape) < 0.5
    single = (rng.random(worst.shape) < SINGLE_REPORT_SHARE) & (other == worst)
    drop = np.where(single, rng.integers(1, 3, worst.shape), 0).astype(np.int8)

    missing = rng.random(worst.shape) < MISSING_HOUR_PROBABILITY
    gap_station = HUB_INDEX[METAR_GAP_STATION]
    gap_first = _day_index(METAR_GAP_FIRST_DAY) * 24
    gap_last = (_day_index(METAR_GAP_LAST_DAY) + 1) * 24
    missing[gap_station, gap_first:gap_last] = True
    rank = np.where(missing, UNKNOWN, rank).astype(np.int8)

    by_day = rank.reshape(N_FLIGHT_HUBS, N_DAYS, 24)
    window = by_day[:, :, DAY_WINDOW[0] : DAY_WINDOW[1]]
    day_class = np.full((N_FLIGHT_HUBS, N_DAYS), DAY_BENIGN, dtype=np.int8)
    day_class[(window >= MARGINAL).sum(axis=2) >= 2] = DAY_MARGINAL
    n_window = DAY_WINDOW[1] - DAY_WINDOW[0]
    day_class[(window == UNKNOWN).sum(axis=2) > 0.10 * n_window] = DAY_UNKNOWN
    # Worst class last, so it wins when several classes have two hours.
    for hour_class in (STRONG_WIND, LOW_VISIBILITY, SNOW_ICE, THUNDERSTORM):
        day_class[(window == hour_class).sum(axis=2) >= 2] = (
            DAY_FIRST_ADVERSE + hour_class - STRONG_WIND
        )
    adverse_hours = (by_day >= STRONG_WIND).sum(axis=2).astype(np.int64)
    calm_wind = rng.integers(2, 15, (N_FLIGHT_HUBS, 2, N_HOURS)).astype(np.int8)
    return Weather(
        rank, worst, other, worst_first, drop, calm_wind, day_class, adverse_hours
    )


# --- step 3: flights ---------------------------------------------------------


@dataclass(frozen=True)
class Route:
    """A directed route as one airport with flights sees it."""

    origin: int  # index into AIRPORTS
    destination: int
    hub: int  # index into FLIGHT_HUBS: the airport whose quota produces the flight
    arrival: bool  # the hub is the destination
    weight: float
    hours: tuple[int, ...]
    base_minutes: float


def _routes(rng: np.random.Generator) -> list[Route]:
    """Three spokes per airport, two long-haul origins at the trap airport, and
    one pair of airports with flights that fly to each other."""
    routes: list[Route] = []
    pair_of = {a: b for a, b in HUB_PAIRS} | {b: a for a, b in HUB_PAIRS}
    for h, hub in enumerate(FLIGHT_HUBS):
        icao = hub.airport.icao
        me = AIRPORT_INDEX[icao]
        partners = [
            (AIRPORT_INDEX[SPOKES[(h * 2 + k) % len(SPOKES)].icao], weight, False)
            for k, weight in enumerate(SPOKE_WEIGHTS)
        ]
        if icao == TRAP_HUB:
            partners += [
                (AIRPORT_INDEX[airport.icao], weight, True)
                for airport, weight in zip(
                    LONG_HAUL, TRAP_LONG_HAUL_WEIGHTS, strict=True
                )
            ]
        for partner, weight, long_haul in partners:
            low, high = LONG_HAUL_BASE_MINUTES if long_haul else SHORT_HAUL_BASE_MINUTES
            base = float(rng.uniform(low, high))
            routes.append(
                Route(
                    partner,
                    me,
                    h,
                    True,
                    weight,
                    LONG_HAUL_ARRIVAL_HOURS if long_haul else STANDARD_HOURS,
                    base,
                )
            )
            routes.append(
                Route(
                    me,
                    partner,
                    h,
                    False,
                    weight,
                    LONG_HAUL_DEPARTURE_HOURS if long_haul else STANDARD_HOURS,
                    base + float(rng.uniform(-4.0, 4.0)),
                )
            )
        if icao in pair_of:
            # An arrival from the paired airport. The same flight is a departure
            # there, and it is taken out of that airport's departure quota.
            routes.append(
                Route(
                    AIRPORT_INDEX[pair_of[icao]],
                    me,
                    h,
                    True,
                    HUB_PAIR_WEIGHT,
                    STANDARD_HOURS,
                    float(rng.uniform(*SHORT_HAUL_BASE_MINUTES)),
                )
            )
    return routes


@dataclass
class Flights:
    """One row per flight, as arrays. Seconds count from 2019-01-01 00:00 UTC."""

    origin: IntArray  # index into AIRPORTS, -1 when the field is empty
    destination: IntArray
    first: IntArray
    last: IntArray
    altitude_first: FloatArray  # metres, NaN when the field is empty
    altitude_last: FloatArray
    route: IntArray  # index into the route list, -1 for background rows
    sequence: IntArray  # running number, the source of the identifiers
    # What the generator knows about the row, for checks. Never written.
    hub: IntArray  # index into FLIGHT_HUBS, -1 for background rows
    arrival: NDArray[np.bool_]
    exposure: IntArray  # hour class, UNKNOWN when both hours lack a report
    effect: FloatArray  # planted minutes
    position_shift: FloatArray  # degrees added to the first position

    def take(self, index: IntArray) -> Flights:
        return Flights(*(getattr(self, f.name)[index] for f in fields(self)))

    @staticmethod
    def concatenate(parts: list[Flights]) -> Flights:
        return Flights(
            *(
                np.concatenate([getattr(part, f.name) for part in parts])
                for f in fields(Flights)
            )
        )


def _quota(official: IntArray, capture: FloatArray) -> IntArray:
    """Flights per day so that the running total follows capture x official."""
    cumulative = np.floor(np.cumsum(official * capture) + 0.5).astype(np.int64)
    return np.diff(cumulative, prepend=0)


def _draw_hours(
    rng: np.random.Generator, routes: list[Route], route: IntArray
) -> IntArray:
    hour = np.zeros(len(route), dtype=np.int64)
    for r in np.unique(route):
        weights = np.asarray(routes[int(r)].hours, dtype=np.float64)
        mask = route == r
        hour[mask] = rng.choice(24, size=int(mask.sum()), p=weights / weights.sum())
    return hour


def _altitudes(
    rng: np.random.Generator, airport: IntArray
) -> tuple[FloatArray, FloatArray]:
    """A barometric altitude close to the airport, in steps of 25 ft."""
    elevation = np.asarray([a.elevation_ft * 0.3048 for a in AIRPORTS] + [300.0])
    raw = elevation[airport] + rng.uniform(-60.0, 450.0, len(airport))
    return np.round(raw / 7.62) * 7.62, raw


def _flights(
    rng: np.random.Generator, official: Official, weather: Weather
) -> tuple[Flights, list[Route]]:
    routes = _routes(rng)
    n_routes = len(routes)
    month_term = rng.uniform(
        -ROUTE_MONTH_RANGE_MINUTES, ROUTE_MONTH_RANGE_MINUTES, (n_routes, N_MONTHS)
    )
    block_term = rng.uniform(
        -ROUTE_BLOCK_RANGE_MINUTES, ROUTE_BLOCK_RANGE_MINUTES, (n_routes, 4)
    )
    base = np.asarray([route.base_minutes for route in routes])
    route_origin = np.asarray([route.origin for route in routes], dtype=np.int64)
    route_destination = np.asarray(
        [route.destination for route in routes], dtype=np.int64
    )
    days = np.arange(
        np.datetime64(FIRST_DAY), np.datetime64(LAST_DAY) + 1, dtype="datetime64[D]"
    )
    day_month = days.astype("datetime64[M]").astype(np.int64) - (2019 - 1970) * 12
    effect_table = np.asarray(
        [[AIR_EFFECT_MINUTES[name][band] for name in CLASS_NAMES] for band in BANDS]
    )
    hold_probability = np.asarray([HOLD_PROBABILITY[band] for band in BANDS])
    hub_airport = np.asarray([AIRPORT_INDEX[hub.airport.icao] for hub in FLIGHT_HUBS])
    airport_hub = np.full(len(AIRPORTS), -1, dtype=np.int64)
    airport_hub[hub_airport] = np.arange(N_FLIGHT_HUBS)
    gaps = [_day_index(day) for day in GAP_DAYS]

    def capture_of(h: int) -> FloatArray:
        capture = np.full(N_DAYS, CAPTURE)
        if FLIGHT_HUBS[h].airport.icao == CAPTURE_STEP_HUB:
            capture[: _day_index(CAPTURE_STEP_FIRST_FULL_DAY)] = CAPTURE_STEP_EARLY
        capture[gaps] = 0.0
        return capture

    def build(h: int, arrival: bool, quota: IntArray) -> Flights:
        mine = [
            i
            for i, route in enumerate(routes)
            if route.hub == h and route.arrival == arrival
        ]
        weights = np.asarray([routes[i].weight for i in mine])
        day = np.repeat(np.arange(N_DAYS), quota)
        n = len(day)
        route = np.asarray(mine)[
            rng.choice(len(mine), size=n, p=weights / weights.sum())
        ]
        hour = _draw_hours(rng, routes, route)
        event = day * 86400 + hour * 3600 + rng.integers(0, 3600, n)
        month = day_month[day]
        minutes = base[route] + month_term[route, month] + block_term[route, hour // 6]
        band = official.band[h, month]
        minutes = minutes + np.where(
            rng.random(n) < hold_probability[band], rng.uniform(*HOLD_MINUTES, n), 0.0
        )
        minutes = minutes + rng.normal(0.0, NOISE_SD_MINUTES, n)
        exposure = np.full(n, UNKNOWN, dtype=np.int64)
        effect = np.zeros(n)
        if arrival:
            hour_index = day * 24 + hour
            before = np.where(
                hour_index > 0, weather.rank[h, np.maximum(hour_index - 1, 0)], UNKNOWN
            )
            exposure = np.maximum(weather.rank[h, hour_index], before).astype(np.int64)
            if FLIGHT_HUBS[h].airport.icao != TRAP_HUB:
                known = np.maximum(exposure, BENIGN)
                effect = effect_table[band, known]
        seconds = np.rint((minutes + effect) * 60).astype(np.int64)
        first = event - seconds if arrival else event
        last = event if arrival else event + seconds
        origin = route_origin[route]
        destination = route_destination[route]
        altitude_first, _ = _altitudes(rng, origin)
        altitude_last, _ = _altitudes(rng, destination)
        return Flights(
            origin,
            destination,
            first,
            last,
            altitude_first,
            altitude_last,
            route,
            np.zeros(n, dtype=np.int64),
            np.full(n, h, dtype=np.int64),
            np.full(n, arrival, dtype=np.bool_),
            exposure,
            effect,
            np.zeros(n),
        )

    parts: list[Flights] = []
    # Arrivals first: an arrival from a paired airport uses up one departure
    # of that airport on its day of first contact.
    paired_departures = np.zeros((N_FLIGHT_HUBS, N_DAYS), dtype=np.int64)
    for h in range(N_FLIGHT_HUBS):
        quota = _quota(official.arrivals[h, OFFICIAL_OFFSET:], capture_of(h))
        arrivals = build(h, True, quota)
        parts.append(arrivals)
        from_hub = airport_hub[arrivals.origin]
        first_day = arrivals.first // 86400
        counted = (from_hub >= 0) & (first_day >= 0)
        np.add.at(paired_departures, (from_hub[counted], first_day[counted]), 1)
    for h in range(N_FLIGHT_HUBS):
        quota = _quota(official.departures[h, OFFICIAL_OFFSET:], capture_of(h))
        # Days with more paired departures than quota are made up for later,
        # so the running total still follows the capture ratio.
        net = np.maximum.accumulate(
            np.maximum(np.cumsum(quota - paired_departures[h]), 0)
        )
        parts.append(build(h, False, np.diff(net, prepend=0)))
    flights = Flights.concatenate(parts)
    flights = _force_edge_cases(rng, flights, hub_airport)
    flights = Flights.concatenate([flights, _background(rng, len(flights.first))])

    # A flight belongs to the file of its day of last contact. The gap days and
    # anything that lands after 2022 are not in any file.
    last_day = flights.last // 86400
    keep = ~np.isin(last_day, gaps) & (last_day < N_DAYS) & (last_day >= 0)
    flights = flights.take(np.flatnonzero(keep))
    flights.sequence = np.arange(len(flights.first), dtype=np.int64)
    flights = _add_duplicates(rng, flights)
    order = np.lexsort((flights.sequence, flights.first, flights.last))
    return flights.take(order), routes


def _force_edge_cases(
    rng: np.random.Generator, flights: Flights, hub_airport: IntArray
) -> Flights:
    """Empty endpoints, self-loops and incomplete tracks, at fixed shares."""
    n = len(flights.first)
    spoke_arrival = flights.arrival & ~np.isin(flights.origin, hub_airport)
    draw = rng.random(n)
    empty_origin = spoke_arrival & (draw < EMPTY_ORIGIN_SHARE)
    self_loop = (
        spoke_arrival
        & (draw >= EMPTY_ORIGIN_SHARE)
        & (draw < EMPTY_ORIGIN_SHARE + SELF_LOOP_SHARE)
    )
    empty_destination = ~flights.arrival & (draw < EMPTY_DESTINATION_SHARE)
    flights.origin[empty_origin] = -1
    flights.destination[empty_destination] = -1
    flights.origin[self_loop] = flights.destination[self_loop]
    flights.first[self_loop] = flights.last[self_loop] - rng.integers(
        20 * 60, 40 * 60, int(self_loop.sum())
    )
    flights.altitude_first[self_loop], _ = _altitudes(rng, flights.origin[self_loop])

    track = rng.random(n)
    high_first = (track < HIGH_FIRST_ALTITUDE_SHARE) | empty_origin
    high_last = (
        (track >= HIGH_FIRST_ALTITUDE_SHARE)
        & (track < HIGH_FIRST_ALTITUDE_SHARE + HIGH_LAST_ALTITUDE_SHARE)
    ) | empty_destination
    missing_last = track > 1 - MISSING_LAST_ALTITUDE_SHARE
    cruise = np.round(rng.uniform(2500.0, 11500.0, n) / 7.62) * 7.62
    flights.altitude_first[high_first] = cruise[high_first]
    flights.altitude_last[high_last] = cruise[high_last]
    flights.altitude_last[missing_last] = np.nan
    return flights


def _background(rng: np.random.Generator, n_hub_rows: int) -> Flights:
    """Rows that touch no airport with flights: other pairs and empty endpoints."""
    n = int(n_hub_rows * BACKGROUND_SHARE)
    others = np.asarray(
        [
            AIRPORT_INDEX[airport.icao]
            for airport in (
                *(hub.airport for hub in HUBS[N_FLIGHT_HUBS:]),
                *SPOKES,
                *LONG_HAUL,
            )
        ]
    )
    origin = others[rng.integers(0, len(others), n)]
    destination = others[rng.integers(0, len(others), n)]
    same = origin == destination
    destination[same] = others[
        (np.searchsorted(others, origin[same]) + 1) % len(others)
    ]
    kind = rng.random(n)
    origin[kind < 0.15] = -1  # both empty, or an empty origin only
    destination[(kind < 0.10) | (kind > 0.90)] = -1
    last = rng.integers(3 * 3600, N_DAYS * 86400, n)
    first = last - rng.integers(40 * 60, 170 * 60, n)
    altitude_first, _ = _altitudes(rng, origin)
    altitude_last, _ = _altitudes(rng, destination)
    return Flights(
        origin,
        destination,
        first,
        last,
        altitude_first,
        altitude_last,
        np.full(n, -1, dtype=np.int64),
        np.zeros(n, dtype=np.int64),
        np.full(n, -1, dtype=np.int64),
        np.zeros(n, dtype=np.bool_),
        np.full(n, UNKNOWN, dtype=np.int64),
        np.zeros(n),
        np.zeros(n),
    )


def _add_duplicates(rng: np.random.Generator, flights: Flights) -> Flights:
    """Rows that repeat the key (aircraft, callsign, first contact) of a flight.

    A shorter copy ends earlier, at altitude, on the same UTC day: the longest
    track has to win. An exact copy differs only in its first position, a
    column that bronze drops, so the two rows are equal after conversion.
    """
    seconds_into_day = flights.last % 86400
    candidates = np.flatnonzero((flights.hub >= 0) & (seconds_into_day > 1800))
    chosen = rng.choice(
        candidates, size=N_SHORTER_DUPLICATES + N_EXACT_DUPLICATES, replace=False
    )
    shorter = flights.take(np.sort(chosen[:N_SHORTER_DUPLICATES]))
    shorter.last = shorter.last - rng.integers(180, 1200, N_SHORTER_DUPLICATES)
    shorter.altitude_last = (
        np.round(rng.uniform(1500.0, 6000.0, N_SHORTER_DUPLICATES) / 7.62) * 7.62
    )
    exact = flights.take(np.sort(chosen[N_SHORTER_DUPLICATES:]))
    exact.position_shift = np.full(N_EXACT_DUPLICATES, 0.0003)
    return Flights.concatenate([flights, shorter, exact])


# --- step 4: ground delay ----------------------------------------------------


@dataclass
class Delay:
    """Arrival delay minutes per hub and day, 2019 to 2022. -1 marks a blank."""

    total: IntArray
    weather: IntArray  # cause W
    deicing: IntArray  # cause D
    base: IntArray  # one non-weather cause per day
    base_cause: IntArray  # 0, 1 or 2: capacity, aerodrome capacity, staffing


def _delay(rng: np.random.Generator, official: Official, weather: Weather) -> Delay:
    arrivals = official.arrivals[:, OFFICIAL_OFFSET:]
    shape = arrivals.shape
    base_rate = np.where(
        rng.random(shape) < BASE_DELAY_PROBABILITY,
        rng.uniform(*BASE_DELAY_RATE, shape),
        0,
    )
    marginal_rate = np.where(
        rng.random(shape) < MARGINAL_DELAY_PROBABILITY,
        rng.uniform(*MARGINAL_DELAY_RATE, shape),
        0,
    )
    base = np.rint(arrivals * base_rate).astype(np.int64)
    day_class = np.full(shape, DAY_BENIGN, dtype=np.int8)
    day_class[:N_FLIGHT_HUBS] = weather.day_class
    weather_minutes = np.where(
        day_class >= DAY_FIRST_ADVERSE,
        GROUND_DELAY_MINUTES_PER_ARRIVAL * arrivals,
        np.where(
            day_class == DAY_MARGINAL, np.rint(arrivals * marginal_rate), 0
        ).astype(np.int64),
    )
    deicing = np.where(
        day_class == DAY_SNOW, np.rint(weather_minutes * SNOW_DEICING_SHARE), 0
    ).astype(np.int64)
    total = base + weather_minutes
    regulated = (arrivals > 0) & ((base_rate > 0) | (weather_minutes > 0))
    return Delay(
        np.where(regulated, total, -1),
        weather_minutes - deicing,
        deicing,
        base,
        rng.integers(0, 3, shape),
    )


# --- the world and its files -------------------------------------------------


@dataclass
class World:
    """Everything one seed produces, before it is written as text."""

    seed: int
    official: Official
    weather: Weather
    flights: Flights
    routes: list[Route]
    delay: Delay


def build(seed: int = DEFAULT_SEED) -> World:
    """Build the world of one seed. Each step draws from its own stream."""
    streams = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(4)]
    official = _official(streams[0])
    weather = _weather(streams[1], official.band)
    flights, routes = _flights(streams[2], official, weather)
    delay = _delay(streams[3], official, weather)
    return World(seed, official, weather, flights, routes, delay)


def _csv(header: str, lines: list[str]) -> bytes:
    return ("\n".join([header, *lines]) + "\n").encode("utf-8")


def _traffic_files(official: Official) -> dict[str, bytes]:
    year, month, _, _ = _calendar()
    first = np.datetime64(OFFICIAL_FIRST_DAY)
    dates = [str(first + d) for d in range(N_OFFICIAL_DAYS)]
    lines: dict[int, list[str]] = {y: [] for y in config.TRAFFIC_YEARS}
    for d in range(N_OFFICIAL_DAYS):
        prefix = (
            f"{year[d]},{month[d] + 1:02d},{MONTH_ABBREVIATIONS[month[d]]},{dates[d]},"
        )
        for h, hub in enumerate(HUBS):
            if not official.present[h, d]:
                continue
            dep, arr = int(official.departures[h, d]), int(official.arrivals[h, d])
            second = f"{dep},{arr},{dep + arr}" if hub.operator_counts else ",,"
            lines[int(year[d])].append(
                f"{prefix}{hub.airport.icao},{hub.airport.city},{hub.state},"
                f"{dep},{arr},{dep + arr},{second}"
            )
    return {
        config.traffic_file_name(y): _csv(schemas.AIRPORT_TRAFFIC.header, rows)
        for y, rows in lines.items()
    }


def _delay_files(official: Official, delay: Delay) -> dict[str, bytes]:
    year, month, _, _ = _calendar()
    first = np.datetime64(OFFICIAL_FIRST_DAY)
    causes = [
        name.removeprefix("DLY_APT_ARR_").removesuffix("_1")
        for name in schemas.AIRPORT_DELAY.names
        if name.startswith("DLY_APT_ARR_") and name != "DLY_APT_ARR_1"
    ]
    base_causes = ("C", "G", "S")
    blank = "," * (len(causes) + 2)
    lines: dict[int, list[str]] = {y: [] for y in config.DELAY_YEARS}
    for d in range(N_DAYS):
        o = d + OFFICIAL_OFFSET
        prefix = (
            f"{year[o]},{month[o] + 1},{MONTH_ABBREVIATIONS[month[o]]},"
            f"{first + o}T00:00:00Z,"
        )
        for h, hub in enumerate(HUBS):
            if not official.present[h, o]:
                continue
            arrivals = int(official.arrivals[h, o])
            total = int(delay.total[h, d])
            head = (
                f"{prefix}{hub.airport.icao},{hub.airport.city},{hub.state},{arrivals},"
            )
            if total < 0:
                lines[int(year[o])].append(f"{head}{blank},v2")
                continue
            minutes = dict.fromkeys(causes, 0)
            minutes["W"] = int(delay.weather[h, d])
            minutes["D"] = int(delay.deicing[h, d])
            minutes[base_causes[int(delay.base_cause[h, d])]] += int(delay.base[h, d])
            delayed = min(arrivals, max(1, total // 9)) if total else 0
            cells = ",".join(str(minutes[cause]) for cause in causes)
            lines[int(year[o])].append(
                f"{head}{total},{cells},{delayed},{min(delayed, total // 25)},v2"
            )
    return {
        config.delay_file_name(y): _csv(schemas.AIRPORT_DELAY.header, rows)
        for y, rows in lines.items()
    }


def _metar_files(weather: Weather) -> dict[str, bytes]:
    first = np.datetime64(FIRST_DAY, "h")
    stamps = [
        str(first + h).replace("T", " ") for h in range(N_HOURS)
    ]  # "2019-01-01 00"
    vsby = [report.vsby for report in REPORTS]
    wxcodes = [report.wxcodes for report in REPORTS]
    gust = [report.gust for report in REPORTS]
    fixed_wind = np.asarray([report.sknt for report in REPORTS])
    files: dict[str, bytes] = {}
    for h, hub in enumerate(FLIGHT_HUBS):
        icao = hub.airport.icao
        at_20 = np.where(weather.worst_first[h], weather.worst[h], weather.other[h])
        at_50 = np.where(weather.worst_first[h], weather.other[h], weather.worst[h])
        reported = weather.rank[h] != UNKNOWN
        lines: list[str] = []
        for slot, (minute, kinds) in enumerate(((20, at_20), (50, at_50))):
            dropped = slot + 1
            calm = weather.calm_wind[h, slot]
            wind = np.where(fixed_wind[kinds] > 0, fixed_wind[kinds], calm)
            keep = np.flatnonzero(reported & (weather.drop[h] != dropped))
            lines += [
                f"{icao},{stamps[i]}:{minute},{vsby[k]},{wxcodes[k]},{gust[k]},{w}.00"
                for i, k, w in zip(
                    keep.tolist(),
                    kinds[keep].tolist(),
                    wind[keep].tolist(),
                    strict=True,
                )
            ]
        lines.sort()  # station and time are fixed-width, so text order is time order
        files[config.metar_file_name(icao)] = _csv(schemas.METAR.header, lines)
    return files


def _airports_file() -> bytes:
    def quoted(text: str) -> str:
        return f'"{text}"' if text else ""

    header = ",".join(f'"{name}"' for name in schemas.OURAIRPORTS.names)
    lines = [
        ",".join(
            (
                str(900001 + i),
                quoted(a.icao),
                quoted(a.kind),
                quoted(f"{a.city} Airport"),
                f"{a.latitude:.4f}",
                f"{a.longitude:.4f}",
                str(a.elevation_ft),
                quoted(CONTINENT.get(a.iso_country, "EU")),
                quoted(a.iso_country),
                quoted(f"{a.iso_country}-ZZ"),
                quoted(a.city),
                quoted("yes" if a.iata else "no"),
                quoted(a.icao),
                quoted(a.iata),
                quoted(a.icao),
                "",
                "",
                "",
                "",
            )
        )
        for i, a in enumerate(AIRPORTS)
    ]
    return _csv(header, lines)


def _stamps(seconds: IntArray) -> NDArray[np.str_]:
    """``2019-01-01 00:43:16+00:00`` for seconds since 2019-01-01 00:00 UTC."""
    instants = np.datetime64(FIRST_DAY, "s") + seconds
    text = np.char.replace(np.datetime_as_string(instants, unit="s"), "T", " ")
    return np.char.add(text, "+00:00")


FLEET_SIZE: Final = 4093
AIRCRAFT_TYPES: Final = ("A320", "B738", "A20N", "E190", "AT76", "")


def _flight_files(flights: Flights) -> dict[str, bytes]:
    n = len(flights.first)
    codes = [airport.icao for airport in AIRPORTS] + [""]
    coordinates = np.asarray(
        [(a.latitude, a.longitude) for a in AIRPORTS] + [(47.0, 9.0)]
    )
    # A duplicate keeps the sequence of its original, and with it the aircraft
    # and the callsign. Two different flights never share aircraft, callsign
    # and first contact: at equal first contact the callsign number repeats
    # every 9,000 sequence numbers and the aircraft every 4,093.
    sequence = flights.sequence
    day_of_first = flights.first // 86400
    callsign_number = (sequence * 7 + day_of_first) % 9000 + 1000
    carrier = np.where(flights.route >= 0, flights.route % 26, 25)
    callsign = [
        f"ZZ{chr(65 + c)}{number}"
        for c, number in zip(carrier.tolist(), callsign_number.tolist(), strict=True)
    ]
    aircraft = sequence % FLEET_SIZE
    icao24 = [f"{0x000100 + a:06x}" for a in aircraft.tolist()]
    registration = [
        f"ZZ-{chr(65 + a % 26)}{chr(65 + a // 26 % 26)}{chr(65 + a // 676 % 26)}"
        if a % 10 < 7
        else ""
        for a in aircraft.tolist()
    ]
    typecode = [AIRCRAFT_TYPES[a % len(AIRCRAFT_TYPES)] for a in aircraft.tolist()]
    number = [
        f"ZZ{value % 9000 + 100}" if value % 5 < 2 else ""
        for value in sequence.tolist()
    ]

    def position(airport: IntArray, column: int, shift: FloatArray) -> list[str]:
        values = coordinates[airport, column] + (sequence % 97 - 48) * 0.0004 + shift
        return np.char.mod("%.4f", values).tolist()  # type: ignore[no-any-return]

    def altitude(values: FloatArray) -> list[str]:
        text = np.char.mod("%.2f", np.nan_to_num(values))
        return np.where(np.isnan(values), "", text).tolist()  # type: ignore[no-any-return]

    last_day = flights.last // 86400
    day = np.char.add(
        np.datetime_as_string(np.datetime64(FIRST_DAY) + last_day, unit="D"),
        " 00:00:00+00:00",
    )
    no_shift = np.zeros(n)
    columns = (
        callsign,
        number,
        icao24,
        registration,
        typecode,
        [codes[i] for i in flights.origin.tolist()],
        [codes[i] for i in flights.destination.tolist()],
        _stamps(flights.first).tolist(),
        _stamps(flights.last).tolist(),
        day.tolist(),
        position(flights.origin, 0, flights.position_shift),
        position(flights.origin, 1, no_shift),
        altitude(flights.altitude_first),
        position(flights.destination, 0, no_shift),
        position(flights.destination, 1, no_shift),
        altitude(flights.altitude_last),
    )
    lines = [",".join(row) for row in zip(*columns, strict=True)]

    month_of_row = (np.datetime64(FIRST_DAY) + last_day).astype("datetime64[M]")
    files: dict[str, bytes] = {}
    for m in range(N_MONTHS):
        month = np.datetime64(FIRST_DAY, "M") + m
        first_day: dt.date = month.astype("datetime64[D]").item()
        last: dt.date = first_day.replace(
            day=((month + 1).astype("datetime64[D]") - 1).item().day
        )
        if last == GAP_DAY:
            last = GAP_DAY - dt.timedelta(days=1)
        rows = np.flatnonzero(month_of_row == month).tolist()
        files[config.flights_file_name(first_day, last)] = _csv(
            schemas.FLIGHTS.header, [lines[i] for i in rows]
        )
    return files


def generate(seed: int = DEFAULT_SEED) -> dict[str, bytes]:
    """The uncompressed content of every file, by path under the data root."""
    world = build(seed)
    paths = config.paths("demo")

    def under(folder: Path, files: dict[str, bytes]) -> dict[str, bytes]:
        relative = folder.relative_to(paths.data_root).as_posix()
        return {f"{relative}/{name}": content for name, content in files.items()}

    return {
        **under(paths.raw_flights, _flight_files(world.flights)),
        **under(paths.eurocontrol, _traffic_files(world.official)),
        **under(paths.eurocontrol, _delay_files(world.official, world.delay)),
        **under(paths.metar, _metar_files(world.weather)),
        **under(paths.ourairports, {config.OURAIRPORTS_FILE: _airports_file()}),
    }


# --- writing -----------------------------------------------------------------

_SOURCE_OF_FOLDER: Final = {
    "eurocontrol": None,  # two specs, told apart by the file name
    "metar": schemas.METAR.name,
    "ourairports": schemas.OURAIRPORTS.name,
    "flights": schemas.FLIGHTS.name,
}


def _source(path: str) -> str:
    folder, name = path.split("/")[-2:]
    if folder == "eurocontrol":
        traffic = name.startswith("airport_traffic_")
        return (schemas.AIRPORT_TRAFFIC if traffic else schemas.AIRPORT_DELAY).name
    source = _SOURCE_OF_FOLDER[folder]
    assert source is not None
    return source


def write(files: dict[str, bytes], seed: int) -> dict[str, manifest.LockEntry]:
    """Compress and write every file under the demo data root, then the lock.

    gzip members carry a zero modification time and no file name, so the same
    content gives the same bytes on one machine. The lock records the hash of
    the content for gzip files, as the real lock does for the files this project
    compresses, and the hash of the stored bytes for the others.
    """
    paths = config.paths("demo")
    entries: dict[str, manifest.LockEntry] = {}
    for path, content in sorted(files.items()):
        source = _source(path)
        name = path.rsplit("/", 1)[1]
        if name.endswith(".bz2"):
            stored = bz2.compress(content, 9)
        else:
            stored = gzip.compress(content, compresslevel=6, mtime=0)
        target = paths.data_root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_bytes(stored)
        os.replace(temporary, target)
        flights = source == schemas.FLIGHTS.name
        uncompressed = name.endswith(".gz") and not flights
        hashed = content if uncompressed else stored
        entries[name] = manifest.LockEntry(
            name=name,
            source=source,
            path=path,
            url=SYNTHETIC_URL.format(seed=seed),
            bytes=len(hashed),
            hashed=manifest.HASHED_UNCOMPRESSED
            if uncompressed
            else manifest.HASHED_FILE,
            sha256=None if flights else hashlib.sha256(hashed).hexdigest(),
            # The real flight files are locked by the md5 their publisher lists.
            md5=hashlib.md5(hashed).hexdigest() if flights else None,
            rows=content.count(b"\n") - 1,
        )
    # A file from an earlier run that this run did not write is not part of
    # the world any more, and ingest refuses files the lock does not list.
    written = {(paths.data_root / path).resolve() for path in files}
    for folder in (
        paths.raw_flights,
        paths.eurocontrol,
        paths.metar,
        paths.ourairports,
    ):
        for stale in folder.iterdir():
            if stale.is_file() and stale.resolve() not in written:
                stale.unlink()
    manifest.write_lock(paths.sources_lock, entries)
    return entries


def run(seed: int) -> int:
    """Entry point of ``headwind synth``. Returns a process exit code."""
    started = time.perf_counter()
    files = generate(seed)
    entries = write(files, seed)
    flight_rows = sum(
        entry.rows or 0
        for entry in entries.values()
        if entry.source == schemas.FLIGHTS.name
    )
    megabytes = sum(len(content) for content in files.values()) / 1e6
    print(
        f"synth: seed {seed}, {len(entries)} files under "
        f"{config.paths('demo').data_root.relative_to(config.root()).as_posix()}/ "
        f"({flight_rows:,} flight rows, {megabytes:.0f} MB of text) "
        f"in {time.perf_counter() - started:.1f} s",
        flush=True,
    )
    return 0
