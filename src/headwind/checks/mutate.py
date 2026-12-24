"""``headwind mutate``: break one rule at a time and require its test to fail.

The working tree is never touched. The files git would list and the demo data
root are copied to a temporary folder. That copy is ingested and built once,
where every expected test has to pass. Each mutation then gets a fresh copy of
it: one literal patch, which must match exactly once, a rebuild, and the named
tests, which have to fail. A broken build or an errored test does not count.

The copies run on this interpreter. ``PYTHONPATH`` and ``HEADWIND_ROOT`` point
them at their own code and data.

It runs from a fresh clone: without demo data the copy writes its own.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from headwind import cli, config

TIER: Final = "demo"
UNKNOWN_MUTATION: Final = 2
# What a copy takes from the demo data root: the inputs, never a built output.
DEMO_INPUTS: Final = (
    "raw",
    "reference",
    "bronze",
    "manifest.json",
    "sources.lock.json",
)


class MutationError(Exception):
    """The suite cannot say whether a rule is tested."""


@dataclass(frozen=True)
class Mutation:
    id: str
    breaks: str
    path: str
    pattern: str
    replacement: str
    # A name with "::" is a pytest node id, any other name is a dbt data test.
    tests: tuple[str, ...]
    reingest: bool = False


_MODELS: Final = "headwind_dbt/models"
_PLANTED: Final = "tests/planted/test_flight_truths.py"

_DEDUPE: Final = """    qualify row_number() over (
        partition by icao24, callsign, first_seen_at
        order by
            last_seen_at desc,
            origin_icao asc nulls last,
            destination_icao asc nulls last,
            altitude_last_m asc nulls last,
            altitude_first_m asc nulls last,
            arrival_date asc
    ) = 1
"""

_OFFICIAL_TRAFFIC: Final = (
    "    select * from {{ ref('stg_eurocontrol__airport_traffic') }}\n"
)

_FLIGHT_ROW_TRAFFIC: Final = """    select
        icao,
        flight_date,
        count(*) as movements,
        count(*) filter (where is_arrival) as arrivals,
        count(*) filter (where not is_arrival) as departures
    from (
        select destination_icao as icao, arrival_date as flight_date, true as is_arrival
        from {{ ref('int_flights_scoped') }}
        union all
        select origin_icao, arrival_date, false
        from {{ ref('int_flights_scoped') }}
    ) as flown
    group by icao, flight_date
"""

MUTATIONS: Final[tuple[Mutation, ...]] = (
    Mutation(
        id="M0",
        breaks="DuckDB session time zone set to Europe/Paris",
        path="headwind_dbt/profiles.yml",
        pattern="TimeZone: 'UTC'",
        replacement="TimeZone: 'Europe/Paris'",
        tests=("assert_arrival_date_is_utc_day_of_last_contact",),
    ),
    Mutation(
        id="M1",
        breaks="empty airport codes of the flight files no longer read as NULL",
        path="src/headwind/ingest/opensky.py",
        # Only the two endpoint columns: without NULLs in the numeric columns
        # too, the reader stops on the first empty altitude and no test runs.
        pattern="{spec.read_csv_sql(source)}",
        replacement=(
            "(select * replace (coalesce(origin, '') as origin, "
            "coalesce(destination, '') as destination) "
            "from {spec.read_csv_sql(source)})"
        ),
        tests=("not_empty_string_int_flights_touching_hubs_origin_icao",),
        reingest=True,
    ),
    Mutation(
        id="M2",
        breaks="duplicate flights are kept",
        path=f"{_MODELS}/intermediate/int_flights_scoped.sql",
        pattern=_DEDUPE,
        replacement="",
        tests=("unique_int_flights_scoped_flight_id",),
    ),
    Mutation(
        id="M3",
        breaks="weather joined one hour away from the event hour",
        path=f"{_MODELS}/marts/mart_flights_at_hub.sql",
        # The hour every weather join starts from, so the whole window moves.
        # Backwards: forwards, the last hour of the period finds no weather and
        # the not-null contract stops the build before any test runs.
        pattern="date_trunc('hour', event_at) as event_hour_at",
        replacement="date_trunc('hour', event_at) - interval 1 hour as event_hour_at",
        tests=(
            "mart_flights_at_hub_weather_hour_is_event_hour",
            f"{_PLANTED}::test_low_visibility_gap",
        ),
    ),
    Mutation(
        id="M4",
        breaks="visibility in miles read as metres",
        path=f"{_MODELS}/staging/stg_iem__metar.sql",
        pattern="vsby * {{ var('visibility_metres_per_mile') }}",
        replacement="vsby * 1",
        tests=("assert_low_visibility_share_under_20_percent",),
    ),
    Mutation(
        id="M5",
        breaks="traffic and its baseline counted from flight rows",
        path=f"{_MODELS}/marts/mart_airport_month.sql",
        pattern=_OFFICIAL_TRAFFIC,
        replacement=_FLIGHT_ROW_TRAFFIC,
        tests=("assert_recovery_ratio_jan_feb_2020_in_band",),
    ),
    Mutation(
        id="M6",
        breaks="pooled estimator, without the comparison inside cells",
        path="src/headwind/analysis/estimator.py",
        pattern="cell_code = np.unique(cells, return_inverse=True)[1].reshape(-1)",
        replacement="cell_code = np.zeros(len(outcome), dtype=np.int64)",
        tests=(f"{_PLANTED}::test_composition_trap",),
    ),
    Mutation(
        id="M7",
        breaks="tracked minutes left outside the route percentiles",
        path=f"{_MODELS}/marts/mart_flights_at_hub.sql",
        pattern=(
            "greatest(weather_known.tracked_minutes, route_bounds.lower_minutes),\n"
            "            route_bounds.upper_minutes"
        ),
        replacement=(
            "weather_known.tracked_minutes,\n            weather_known.tracked_minutes"
        ),
        tests=(
            f"{_PLANTED}::test_minutes_are_clipped_to_the_percentiles_of_the_route",
        ),
    ),
)


def apply_patch(root: Path, mutation: Mutation) -> None:
    """Replace the pattern in its file, which must hold it exactly once."""
    target = root / mutation.path
    text = target.read_text(encoding="utf-8")
    found = text.count(mutation.pattern)
    if found != 1:
        raise MutationError(
            f"{mutation.id}: pattern found {found} times in {mutation.path}, not once"
        )
    patched = text.replace(mutation.pattern, mutation.replacement)
    target.write_text(patched, encoding="utf-8", newline="\n")


def copy_tree(source: Path, destination: Path) -> None:
    """Copy tracked and unignored files, the demo inputs and the dbt packages.

    Raw flights, bronze, the built databases and ``.venv`` are all ignored by
    git, so the listing never holds them.
    """
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=source,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8")
    for name in filter(None, listing.split("\0")):
        if not (source / name).is_file():  # deleted and not yet committed
            continue
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, destination / name)

    demo = config.paths(TIER).data_root.relative_to(config.root())
    (destination / demo).mkdir(parents=True, exist_ok=True)
    for name in DEMO_INPUTS:
        item = source / demo / name
        if item.is_dir():
            shutil.copytree(item, destination / demo / name)
        elif item.is_file():
            shutil.copy2(item, destination / demo / name)

    packages = Path(config.DBT_PROJECT_DIR) / "dbt_packages"
    if (source / packages).is_dir():
        shutil.copytree(source / packages, destination / packages)


def _run(copy: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """``python -m ...`` inside a copy, on the copy's code and data."""
    environment = os.environ | {
        "HEADWIND_ROOT": str(copy),
        "PYTHONPATH": str(copy / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    return subprocess.run(
        [sys.executable, "-m", *arguments],
        cwd=copy,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _require(result: subprocess.CompletedProcess[str], what: str) -> None:
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-30:])
        raise MutationError(f"{what} exited {result.returncode}\n{tail}")


def _dbt(copy: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return _run(
        copy,
        "dbt.cli.main",
        *arguments,
        "--target",
        TIER,
        "--vars",
        json.dumps(config.dbt_vars(TIER)),
        "--project-dir",
        config.DBT_PROJECT_DIR,
        "--profiles-dir",
        config.DBT_PROJECT_DIR,
    )


def _dbt_statuses(copy: Path, target: str = "target") -> dict[str, str]:
    """Status of every data test of the last dbt invocation, by test name."""
    path = copy / config.DBT_PROJECT_DIR / target / "run_results.json"
    if not path.exists():
        return {}
    results = json.loads(path.read_text(encoding="utf-8"))["results"]
    return {
        # test.<project>.<name>[.<hash>]
        str(result["unique_id"]).split(".")[2]: str(result["status"])
        for result in results
        if str(result["unique_id"]).startswith("test.")
    }


def _outcome(copy: Path, test: str) -> str:
    """``pass``, ``fail`` or ``error`` for one named test, run in a copy."""
    if "::" in test:
        result = _run(copy, "pytest", test, "-q", "-rfE", "-p", "no:cacheprovider")
        if result.returncode == 0:
            return "pass"
        failed = any(
            line.startswith(f"FAILED {test}") for line in result.stdout.splitlines()
        )
        return "fail" if failed else "error"
    path = copy / config.DBT_PROJECT_DIR / "target" / "run_results.json"
    path.unlink(missing_ok=True)
    result = _dbt(copy, "test", "--select", test)
    status = _dbt_statuses(copy).get(test)
    if status == "pass" and result.returncode == 0:
        return "pass"
    return "fail" if status == "fail" and result.returncode != 0 else "error"


def prepare_base(base: Path, mutations: tuple[Mutation, ...]) -> None:
    """Copy, ingest and build once. Every expected test must pass here.

    A fresh clone has neither demo data nor dbt packages: the copy writes the
    synthetic world itself, and its build installs the packages.
    """
    copy_tree(config.root(), base)
    probe = _run(base, "headwind.checks.mutate")
    _require(probe, "import of the copied package")
    imported = Path(probe.stdout.strip()).resolve()
    if not imported.is_relative_to(base.resolve()):
        raise MutationError(f"the copy would run the code of {imported}")
    if not (base / config.paths(TIER).raw_flights.relative_to(config.root())).is_dir():
        _require(_run(base, "headwind.cli", "synth"), "synth")
    for stage in ("ingest", "build"):
        _require(
            _run(base, "headwind.cli", stage, "--tier", TIER),
            f"unpatched {stage}",
        )
    built = _dbt_statuses(base, cli.dbt_target_path(TIER))
    for test in (test for mutation in mutations for test in mutation.tests):
        status = _outcome(base, test) if "::" in test else built.get(test, "missing")
        if status != "pass":
            raise MutationError(f"unpatched run of {test}: {status}")


def run_mutation(base: Path, copy: Path, mutation: Mutation) -> bool:
    """True when every named test fails on a patched copy of ``base``."""
    shutil.copytree(base, copy)
    apply_patch(copy, mutation)
    if mutation.reingest:
        # The manifest would accept the bronze files of the unpatched reader.
        bronze = config.paths(TIER).bronze_flights.relative_to(config.root())
        shutil.rmtree(copy / bronze)
        _require(
            _run(copy, "headwind.cli", "ingest", "--tier", TIER),
            f"{mutation.id}: ingest of the patched copy",
        )
    _require(_dbt(copy, "run"), f"{mutation.id}: build of the patched copy")
    caught = True
    for test in mutation.tests:
        status = _outcome(copy, test)
        print(f"{mutation.id}: {test}: {status}", flush=True)
        caught = caught and status == "fail"
    return caught


def receipt_rows(results: list[tuple[Mutation, bool]]) -> list[dict[str, object]]:
    return [
        {
            "id": mutation.id,
            "break": mutation.breaks,
            "expected_failing_test": "; ".join(mutation.tests),
            "caught": caught,
            "tier": TIER,
        }
        for mutation, caught in results
    ]


def write_receipt(results: list[tuple[Mutation, bool]]) -> None:
    path = config.mutations_receipt()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(receipt_rows(results), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def run(only: str | None) -> int:
    selected = tuple(m for m in MUTATIONS if only in (None, m.id))
    if not selected:
        known = ", ".join(mutation.id for mutation in MUTATIONS)
        print(f"unknown mutation {only!r}; choose from {known}")
        return UNKNOWN_MUTATION
    results: list[tuple[Mutation, bool]] = []
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="hw-", ignore_cleanup_errors=True) as top:
        base = Path(top) / "base"
        try:
            print("mutate: unpatched copy, ingest and build", flush=True)
            prepare_base(base, selected)
        except MutationError as error:
            print(f"mutate: {error}")
            return 1
        for mutation in selected:
            copy = Path(top) / mutation.id
            try:
                results.append((mutation, run_mutation(base, copy, mutation)))
            except MutationError as error:
                errors.append(str(error))
                results.append((mutation, False))
                print(f"mutate: {error}")
            shutil.rmtree(copy, ignore_errors=True)

    caught = sum(flag for _, flag in results)
    missed = ", ".join(mutation.id for mutation, flag in results if not flag)
    print(f"mutate: {caught} of {len(results)} mutations caught")
    if missed:
        print(f"mutate: not caught: {missed}")
    # A receipt describes the whole table: a single mutation leaves it alone.
    if only is None:
        write_receipt(results)
    return 1 if missed or errors else 0


if __name__ == "__main__":
    # Run inside a copy: which package does that interpreter import?
    import headwind

    print(headwind.__file__)
