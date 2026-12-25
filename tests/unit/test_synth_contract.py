"""The synthetic world keeps the contract of the real files.

Header and format contract on every file, equal content on a second run, and
the presence of each forced edge case. Every row read here is invented by the
generator.
"""

from __future__ import annotations

import bz2
import datetime as dt
import gzip
import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest

from headwind import config, schemas
from headwind.ingest import manifest, opensky
from headwind.synth import generate

SEED = generate.DEFAULT_SEED


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[config.TierPaths]:
    """`headwind synth` run once into a temporary root."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HEADWIND_ROOT", str(tmp_path_factory.mktemp("synth")))
        assert generate.run(SEED) == 0
        yield config.paths("demo")


@pytest.fixture(scope="module")
def tables(demo: config.TierPaths) -> Iterator[duckdb.DuckDBPyConnection]:
    """The written files, read with the pinned specs."""
    with config.connect() as connection:
        sources = {
            "flights": (schemas.FLIGHTS, demo.raw_flights / "flightlist_*.csv.gz"),
            "traffic": (
                schemas.AIRPORT_TRAFFIC,
                demo.eurocontrol / "airport_traffic_*.csv.gz",
            ),
            "metar": (schemas.METAR, demo.metar / "*.csv.gz"),
            "airports": (schemas.OURAIRPORTS, demo.ourairports / "airports.csv.gz"),
        }
        for name, (spec, path) in sources.items():
            connection.execute(
                f"create temporary table {name} as "
                f"select * from {spec.read_csv_sql(path)}"
            )
        yield connection


def _content(path: Path) -> bytes:
    opener = bz2.open if path.suffix == ".bz2" else gzip.open
    with opener(path, "rb") as handle:
        return handle.read()


def _row(connection: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    row = connection.execute(sql).fetchone()
    assert row is not None
    return row


def _one(connection: duckdb.DuckDBPyConnection, sql: str) -> int:
    return int(_row(connection, sql)[0])


def _first_and_last_day(month: int) -> tuple[dt.date, dt.date]:
    first = dt.date(2019 + month // 12, month % 12 + 1, 1)
    following = dt.date(2019 + (month + 1) // 12, (month + 1) % 12 + 1, 1)
    return first, following - dt.timedelta(days=1)


def test_file_names_follow_the_real_layout(demo: config.TierPaths) -> None:
    flights = []
    for month in range(48):
        first, last = _first_and_last_day(month)
        if last == generate.GAP_DAY:
            last -= dt.timedelta(days=1)
        flights.append(config.flights_file_name(first, last))
    stations = [hub.airport.icao for hub in generate.FLIGHT_HUBS]
    assert sorted(p.name for p in demo.raw_flights.iterdir()) == sorted(flights)
    assert "flightlist_20210501_20210530.csv.gz" in flights
    assert all(config.FLIGHTS_FILE_RE.match(name) for name in flights)
    assert sorted(p.name for p in demo.eurocontrol.iterdir()) == sorted(
        [config.traffic_file_name(year) for year in config.TRAFFIC_YEARS]
        + [config.delay_file_name(year) for year in config.DELAY_YEARS]
    )
    assert sorted(p.name for p in demo.metar.iterdir()) == sorted(
        config.metar_file_name(icao) for icao in stations
    )
    assert [p.name for p in demo.ourairports.iterdir()] == [config.OURAIRPORTS_FILE]
    assert stations == sorted(generate.EXPECTED_STUDY + generate.EXPECTED_RESERVE)


def test_header_contract_and_lock_on_every_file(demo: config.TierPaths) -> None:
    lock = manifest.read_lock(demo.sources_lock)
    on_disk = {
        path.name
        for folder in (demo.raw_flights, demo.eurocontrol, demo.metar, demo.ourairports)
        for path in folder.iterdir()
    }
    assert set(lock) == on_disk
    assert len(lock) == 48 + 5 + 4 + 8 + 1
    for entry in lock.values():
        path = demo.data_root / entry.path
        schemas.SPECS[entry.source].check_file(path)
        manifest.verify(entry, demo.data_root)
        assert entry.rows == manifest.count_rows(path) > 0, entry.name
        if path.suffix == ".gz":
            # Bytes 4 to 7 of a gzip member hold its modification time.
            assert path.read_bytes()[4:8] == b"\x00\x00\x00\x00", entry.name


def test_two_runs_give_equal_content(demo: config.TierPaths) -> None:
    def sha256(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    second = generate.generate(SEED)
    first = {path: sha256(_content(demo.data_root / path)) for path in sorted(second)}
    assert first == {path: sha256(content) for path, content in sorted(second.items())}
    for content in second.values():
        assert b"\r" not in content and content.endswith(b"\n")
        content.decode("utf-8")


def test_every_row_parses_with_the_pinned_types(
    demo: config.TierPaths, tables: duckdb.DuckDBPyConnection
) -> None:
    lock = manifest.read_lock(demo.sources_lock)
    for table, spec in (
        ("flights", schemas.FLIGHTS),
        ("traffic", schemas.AIRPORT_TRAFFIC),
        ("metar", schemas.METAR),
        ("airports", schemas.OURAIRPORTS),
    ):
        expected = sum(e.rows or 0 for e in lock.values() if e.source == spec.name)
        assert _one(tables, f"select count(*) from {table}") == expected
    # A flight belongs to the file of its UTC day of last contact.
    assert (
        _one(
            tables,
            "select count(*) from flights "
            "where day <> date_trunc('day', lastseen) or firstseen >= lastseen",
        )
        == 0
    )
    by_month = dict(
        tables.execute(
            "select strftime(day, '%Y%m'), count(*) from flights group by 1"
        ).fetchall()
    )
    assert {
        name[len("flightlist_") :][:6]: entry.rows
        for name, entry in lock.items()
        if entry.source == schemas.FLIGHTS.name
    } == by_month
    assert _one(tables, "select count(*) from traffic") == _one(
        tables,
        "select count(*) from traffic where FLT_DEP_1 + FLT_ARR_1 = FLT_TOT_1 "
        "and YEAR = year(FLT_DATE) and cast(MONTH_NUM as integer) = month(FLT_DATE)",
    )
    assert _one(tables, "select count(*) from metar where gust < sknt") == 0
    assert tables.execute("select min(valid), max(valid) from metar").fetchone() == (
        dt.datetime(2019, 1, 1, 0, 20),
        dt.datetime(2022, 12, 31, 23, 50),
    )
    assert _one(tables, "select count(*) - count(distinct ident) from airports") == 0


def test_delay_files_keep_the_format_of_the_real_family(
    demo: config.TierPaths,
) -> None:
    names = schemas.AIRPORT_DELAY.names
    blank = regulated = 0
    for year in config.DELAY_YEARS:
        lines = _content(demo.eurocontrol / config.delay_file_name(year)).decode()
        for line in lines.splitlines()[1:]:
            row = dict(zip(names, line.split(","), strict=True))
            assert row["FLT_DATE"].startswith(f"{year}-")
            assert row["FLT_DATE"].endswith("T00:00:00Z")
            assert row["MONTH_NUM"] == str(int(row["FLT_DATE"][5:7]))
            cells = [row[name] for name in names if "DLY" in name]
            if row["DLY_APT_ARR_1"] == "":
                # An unregulated day: every delay cell is blank, not zero.
                assert set(cells) == {""}
                blank += 1
            else:
                causes = [row[n] for n in names if n.startswith("DLY_APT_ARR_")][1:]
                assert sum(map(int, causes)) == int(row["DLY_APT_ARR_1"])
                assert int(row["FLT_ARR_1"]) > 0
                regulated += 1
    assert blank > regulated > 1000


def test_empty_endpoints_and_self_loops(tables: duckdb.DuckDBPyConnection) -> None:
    hubs = ", ".join(f"'{hub.airport.icao}'" for hub in generate.FLIGHT_HUBS)
    counts = tables.execute(
        f"""
        select
            count(*) filter (where origin is null and destination in ({hubs})),
            count(*) filter (where destination is null and origin in ({hubs})),
            count(*) filter (where origin is null and destination is null),
            count(*) filter (where origin = destination and origin in ({hubs})),
            count(*) filter (where origin = '' or destination = ''),
            count(*) filter (where altitude_2 is null),
            count(*) filter (where origin not in ({hubs})
                and destination not in ({hubs}))
        from flights
        """
    ).fetchone()
    assert counts is not None
    empty_origin, empty_destination, both, loops, empty_text, no_altitude, other = (
        counts
    )
    assert min(empty_origin, empty_destination) > 1000
    assert both > 100 and loops > 100 and no_altitude > 100 and other > 1000
    assert empty_text == 0


def test_utc_day_boundaries_in_january_and_july(
    tables: duckdb.DuckDBPyConnection,
) -> None:
    hubs = ", ".join(f"'{hub.airport.icao}'" for hub in generate.FLIGHT_HUBS)
    rows = tables.execute(
        f"""
        select
            month(lastseen),
            count(*) filter (where hour(lastseen) >= 22),
            count(*) filter (where cast(firstseen as date) < cast(lastseen as date))
        from flights
        where destination in ({hubs}) and month(lastseen) in (1, 7)
        group by 1
        order by 1
        """
    ).fetchall()
    assert [row[0] for row in rows] == [1, 7]
    # Late arrivals change calendar day under a zone east of UTC.
    assert all(late > 100 and crossing > 100 for _, late, crossing in rows)
    assert _one(tables, "select count(*) from flights where year(firstseen) = 2018") > 0


def test_near_duplicates_on_the_flight_key(tables: duckdb.DuckDBPyConnection) -> None:
    shorter, exact, larger = _row(
        tables,
        """
        select
            count(*) filter (where n = 2 and tracks = 2),
            count(*) filter (where n = 2 and tracks = 1 and positions = 2),
            count(*) filter (where n > 2)
        from (
            select
                count(*) as n,
                count(distinct lastseen) as tracks,
                count(distinct latitude_1) as positions
            from flights
            group by icao24, callsign, firstseen
            having count(*) > 1
        )
        """,
    )
    assert shorter == generate.N_SHORTER_DUPLICATES
    assert exact == generate.N_EXACT_DUPLICATES
    assert larger == 0


def test_missing_last_day_of_one_month(tables: duckdb.DuckDBPyConnection) -> None:
    days = dict(
        tables.execute(
            "select strftime(day, '%Y-%m'), count(distinct day) from flights group by 1"
        ).fetchall()
    )
    assert days["2021-05"] == 30
    expected = {
        f"{first:%Y-%m}": last.day
        for first, last in map(_first_and_last_day, range(48))
    }
    for day in generate.GAP_DAYS:
        expected[f"{day:%Y-%m}"] -= 1
    assert days == expected
    assert generate.GAP_DAY in generate.GAP_DAYS
    for day in generate.GAP_DAYS:
        gap = day.isoformat()
        assert (
            _one(
                tables,
                "select count(*) from flights "
                f"where cast(lastseen as date) = '{gap}' or cast(day as date) = '{gap}'",
            )
            == 0
        )
        # The official files still report that day.
        assert _one(
            tables, f"select count(*) from traffic where FLT_DATE = '{gap}'"
        ) == len(generate.HUBS)


def test_gap_days_equal_the_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ingest excuses exactly the seed's days, so the two lists must not drift."""
    monkeypatch.delenv("HEADWIND_ROOT", raising=False)
    assert frozenset(generate.GAP_DAYS) == opensky.known_gaps()


def test_closure_and_late_opening_leave_no_official_rows(
    tables: duckdb.DuckDBPyConnection,
) -> None:
    first, last = generate.CLOSURE_FIRST_DAY, generate.CLOSURE_LAST_DAY
    closed = generate.CLOSURE_HUB
    during = f"between '{first}' and '{last}'"
    assert (
        _one(
            tables,
            f"select count(*) from traffic where APT_ICAO = '{closed}' and FLT_DATE {during}",
        )
        == 0
    )
    assert (
        _one(
            tables,
            f"select count(*) from traffic where APT_ICAO = '{closed}' "
            f"and FLT_DATE in ('{first - dt.timedelta(days=1)}', "
            f"'{last + dt.timedelta(days=1)}')",
        )
        == 2
    )
    assert (
        _one(
            tables,
            f"select count(*) from flights where cast(lastseen as date) {during} "
            f"and (origin = '{closed}' or destination = '{closed}')",
        )
        == 0
    )
    assert closed in generate.EXPECTED_RESERVE
    opening = tables.execute(
        "select min(FLT_DATE), count(*) filter (where YEAR = 2019) from traffic "
        f"where APT_ICAO = '{generate.LATE_OPENING_HUB}'"
    ).fetchone()
    assert opening == (generate.LATE_OPENING_FIRST_DAY, 275)


def test_metar_station_with_a_gap(tables: duckdb.DuckDBPyConnection) -> None:
    station = generate.METAR_GAP_STATION
    first = generate.METAR_GAP_FIRST_DAY
    last = generate.METAR_GAP_LAST_DAY
    inside = f"cast(valid as date) between '{first}' and '{last}'"
    assert (
        _one(
            tables,
            f"select count(*) from metar where station = '{station}' and {inside}",
        )
        == 0
    )
    assert (
        _one(tables, f"select count(distinct station) from metar where {inside}")
        == len(generate.FLIGHT_HUBS) - 1
    )
    assert (
        _one(
            tables,
            f"select count(*) from metar where station = '{station}' and cast(valid as date) "
            f"in ('{first - dt.timedelta(days=1)}', '{last + dt.timedelta(days=1)}')",
        )
        > 80
    )
    # Every token the weather rules tell apart occurs, alone or with others.
    tokens = {
        str(row[0])
        for row in tables.execute(
            "select distinct unnest(string_split(wxcodes, ' ')) from metar"
        ).fetchall()
    }
    assert {"TS", "TSRA", "VCTS", "SN", "-SN", "FZRA", "FG", "BR", "-RA"} <= tokens
    assert tables.execute("select min(vsby), max(vsby) from metar").fetchone() == (
        0.12,
        6.21,
    )


def test_load_bands_stay_clear_of_their_thresholds() -> None:
    """The planted effects depend on the load band, so no airport-month of the
    default world may sit close enough to a threshold for rounding to move it."""
    official = generate.build(SEED).official
    ratio = official.ratio[: generate.N_FLIGHT_HUBS, 12:]
    for threshold in (generate.HIGH_LOAD_RATIO, generate.LOW_LOAD_RATIO):
        assert abs(ratio - threshold).min() > 0.01
    assert set(official.band[: generate.N_FLIGHT_HUBS].ravel()) == {0, 1, 2}
