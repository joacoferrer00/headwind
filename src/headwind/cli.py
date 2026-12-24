"""The ``headwind`` command line: three tier commands and the stages behind them.

    headwind demo                      synthetic world end to end, with planted tests
    headwind official [--check]        real official files, no flight rows
    headwind full                      every published number, from the local flight files

    headwind synth [--seed N]
    headwind ingest --tier T [--only X] [--verify]
    headwind build --tier T [--select S]
    headwind analyse --tier T [--draws N]
    headwind export --tier T
    headwind recalculate [--tier T]
    headwind site [--tier T]
    headwind check [--only NAME]
    headwind mutate [--only ID]

Each stage is one function in the module that owns it, imported when the
command runs. Every function returns a process exit code.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

from headwind import __version__, config
from headwind.checks import stale

README_FIGURE = "docs/img/finding.svg"
DEMO_SEED = 7
DEMO_BOOTSTRAP_DRAWS = 200

# stage -> (module, function)
OWNERS: dict[str, tuple[str, str]] = {
    "synth": ("headwind.synth.generate", "run"),
    "ingest": ("headwind.ingest", "run"),
    "analyse_official": ("headwind.analysis.official", "run"),
    "analyse_flights": ("headwind.analysis.flights", "run"),
    "export": ("headwind.export", "run"),
    "recalculate": ("headwind.checks.recalculate", "run"),
    "site": ("headwind.site.build", "run"),
    "check": ("headwind.checks", "run"),
    "mutate": ("headwind.checks.mutate", "run"),
}


def _say(message: str) -> None:
    print(f"headwind: {message}", file=sys.stderr, flush=True)


def _call(stage: str, **kwargs: Any) -> int:
    """Import the owner of a stage and run it."""
    module, function = OWNERS[stage]
    return int(getattr(importlib.import_module(module), function)(**kwargs))


# --- run receipt -----------------------------------------------------------


def update_run_receipt(tier: str, patch: dict[str, Any]) -> None:
    """Merge ``patch`` into the local run receipt of a tier, atomically.

    Dict values are merged one level deep, so ``{"minutes": {"build": 3.1}}``
    keeps the minutes of the other stages.
    """
    path = config.paths(tier).run_receipt
    receipt: dict[str, Any] = {}
    if path.exists():
        receipt = json.loads(path.read_text(encoding="utf-8"))
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(receipt.get(key), dict):
            receipt[key].update(value)
        else:
            receipt[key] = value
    _write_json(path, receipt)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, path)


def _timed(tier: str, stage: str, run: Callable[[], int]) -> int:
    """Run one stage, print its duration and record its minutes on success."""
    started = time.perf_counter()
    code = run()
    seconds = time.perf_counter() - started
    _say(f"{stage} ({tier}) exit {code} after {seconds:.1f} s")
    if code == 0:
        update_run_receipt(tier, {"minutes": {stage: round(seconds / 60, 3)}})
    return code


def _chain(tier: str, stages: Sequence[tuple[str, Callable[[], int]]]) -> int:
    """Run stages in order and stop at the first one that fails."""
    for stage, run in stages:
        code = _timed(tier, stage, run)
        if code != 0:
            return code
    return 0


# --- stages ----------------------------------------------------------------


def _synth(seed: int) -> int:
    return _call("synth", seed=seed)


def _ingest(tier: str, only: str | None = None, verify: bool = False) -> int:
    return _call("ingest", tier=tier, only=only, verify=verify)


def _dbt(arguments: Sequence[str]) -> int:
    """Run dbt from the repository root, where the profile paths resolve."""
    command = [
        sys.executable,
        # dbt imports its own entry module first, which runpy reports on every run.
        "-W",
        "ignore::RuntimeWarning:runpy",
        "-m",
        "dbt.cli.main",
        *arguments,
        "--project-dir",
        config.DBT_PROJECT_DIR,
        "--profiles-dir",
        config.DBT_PROJECT_DIR,
    ]
    return subprocess.run(command, cwd=config.root(), check=False).returncode


def dbt_target_path(tier: str) -> str:
    """dbt artifacts of a tier, relative to the project.

    One folder per tier, so a run of another tier never replaces the run
    results that a receipt is counted from.
    """
    return f"target/{tier}"


def _run_results(tier: str) -> Path:
    project = config.root() / config.DBT_PROJECT_DIR
    return project / dbt_target_path(tier) / "run_results.json"


def _dbt_counts(path: Path) -> dict[str, int]:
    """Node and test counts of one dbt invocation, from its run results.

    A ``no-op`` node (the exposure) has nothing to run: it is not counted, and
    in particular it is not a skip.
    """
    counts = {
        "pass": 0,
        "warn": 0,
        "error": 0,
        "skip": 0,
        "data_tests": 0,
        "unit_tests": 0,
    }
    for result in json.loads(path.read_text(encoding="utf-8"))["results"]:
        status = str(result["status"])
        if status == "no-op":
            continue
        if status in ("pass", "success"):
            counts["pass"] += 1
        elif status == "warn":
            counts["warn"] += 1
        elif status in ("error", "fail", "runtime error"):
            counts["error"] += 1
        else:
            counts["skip"] += 1
        unique_id = str(result["unique_id"])
        if unique_id.startswith("test."):
            counts["data_tests"] += 1
        elif unique_id.startswith("unit_test."):
            counts["unit_tests"] += 1
    return counts


def _dbt_warnings(path: Path) -> list[dict[str, Any]]:
    """The tests that warned, by name, with the rows each one found."""
    return [
        {
            # test.<project>.<name>[.<hash>]
            "test": str(result["unique_id"]).split(".")[2],
            "rows": result["failures"],
        }
        for result in json.loads(path.read_text(encoding="utf-8"))["results"]
        if result["status"] == "warn"
    ]


# Layer of the receipt -> flights per year, read from the built database.
LAYER_ROWS_SQL: dict[str, str] = {
    "bronze": (
        "select substr(year_month, 1, 4), sum(file_rows) "
        "from main.int_flights_monthly_profile group by 1 order by 1"
    ),
    "scoped": (
        "select year(arrival_date), count(*) "
        "from main.int_flights_scoped group by 1 order by 1"
    ),
    "analysed": (
        "select substr(year_month, 1, 4), count(*) from main.mart_flights_at_hub "
        "where hub_role = 'arrival' and hub_airport_role = 'study' "
        "group by 1 order by 1"
    ),
}


def _layer_rows(tier: str) -> dict[str, dict[str, int]]:
    connection = config.connect(tier, read_only=True)
    try:
        return {
            layer: {
                str(year): int(count)
                for year, count in connection.execute(sql).fetchall()
            }
            for layer, sql in LAYER_ROWS_SQL.items()
        }
    finally:
        connection.close()


def _build(tier: str, select: str | None = None) -> int:
    paths = config.paths(tier)
    paths.database.parent.mkdir(parents=True, exist_ok=True)
    project = config.root() / config.DBT_PROJECT_DIR
    if not (project / "dbt_packages").is_dir():
        code = _dbt(["deps"])
        if code != 0:
            return code
    arguments = [
        "build",
        "--target",
        tier,
        "--vars",
        json.dumps(config.dbt_vars(tier)),
    ]
    if tier == "official":
        arguments += ["--exclude", "tag:flights"]
    if select:
        arguments += ["--select", select]
    arguments += ["--target-path", dbt_target_path(tier)]
    results = _run_results(tier)
    results.unlink(missing_ok=True)
    code = _dbt(arguments)
    patch: dict[str, Any] = {}
    # A selection counts only part of the project: the receipt keeps the counts
    # of the last whole build.
    if select is None and results.exists():
        patch["dbt"] = {
            **_dbt_counts(results),
            "warnings": _dbt_warnings(results),
        }
    if code == 0 and tier != "official":
        patch["rows"] = _layer_rows(tier)
    if patch:
        update_run_receipt(tier, patch)
    return code


def _analyse(tier: str, draws: int | None = None) -> int:
    """Official analyses first: the flight analysis reads their validation."""
    code = _call("analyse_official", tier=tier, check=False)
    if code != 0 or tier == "official":
        return code
    return _call("analyse_flights", tier=tier, draws=draws)


def _export(tier: str) -> int:
    return _call("export", tier=tier)


def _recalculate(tier: str) -> int:
    return _call("recalculate", tier=tier)


def _site(tier: str) -> int:
    code = _call("site", tier=tier)
    if code == 0 and tier == "full":
        # The README shows the opening chart of the page, so the two stay equal.
        figure = config.paths(tier).site_out / "finding.svg"
        shutil.copyfile(figure, config.root() / README_FIGURE)
    return code


def _passed_tests(report: Path) -> int:
    """Passed tests in a JUnit XML report."""
    suites = ElementTree.parse(report).getroot().iter("testsuite")
    return sum(
        int(suite.get("tests", "0"))
        - sum(int(suite.get(key, "0")) for key in ("failures", "errors", "skipped"))
        for suite in suites
    )


def _pytest(tier: str, target: str) -> int:
    """Run the tests under ``target`` and put the passed count in the receipt."""
    report = config.paths(tier).run_receipt.with_name("pytest.xml")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.unlink(missing_ok=True)
    command = [sys.executable, "-m", "pytest", target, "-q", f"--junitxml={report}"]
    code = subprocess.run(command, cwd=config.root(), check=False).returncode
    if code == 0:
        update_run_receipt(tier, {"pytest": {"passed": _passed_tests(report)}})
    return code


def _git(*arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=config.root(),
        check=False,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _ram_gb() -> float | None:
    if sys.platform == "win32":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        total = int(status.ullTotalPhys)
    else:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return round(total / 1024**3, 1)


def _source_state() -> dict[str, Any]:
    """The code a run starts from. ``code_hash`` is the one of ``meta.json``."""
    return {
        "code_hash": stale.code_hash(),
        "git_sha": _git("rev-parse", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")),
    }


def _parquet_bytes(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*.parquet"))


def output_hashes(folder: Path) -> dict[str, str]:
    """sha256 of every result file, with LF line endings as git stores them."""
    return {
        path.name: hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for path in sorted(folder.glob("*.json"))
    }


def _publish_run_receipt(source_state: dict[str, Any]) -> int:
    """Copy the full-tier run receipt to the committed one, with run identity.

    ``source_state`` was read before the first stage: the run itself rewrites
    committed result files, and an edit made while it ran voids the receipt.
    ``outputs`` ties the receipt to the bytes of the result files.
    ``machine`` holds CPU count, RAM and OS name and nothing else: no host name,
    no user name, no path.
    """
    if stale.code_hash() != source_state["code_hash"]:
        _say("the code changed during the run: no receipt published, run it again")
        return 1
    source = config.paths("full").run_receipt
    receipt: dict[str, Any] = json.loads(source.read_text(encoding="utf-8"))
    tools = ("duckdb", "dbt-core", "dbt-duckdb", "numpy", "scipy")
    receipt.update(
        {
            "built_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            **source_state,
            "outputs": output_hashes(config.paths("full").site_data),
            "database_gb": round(config.paths("full").database.stat().st_size / 1e9, 1),
            "parquet_gb": round(_parquet_bytes(config.paths("full").bronze) / 1e9, 1),
            "machine": {
                "cpu_count": os.cpu_count(),
                "ram_gb": _ram_gb(),
                "os": platform.system(),
            },
            "versions": {
                "python": platform.python_version(),
                **{tool: metadata.version(tool) for tool in tools},
            },
        }
    )
    _write_json(config.paths("full").site_receipts / "run.json", receipt)
    return 0


# --- commands --------------------------------------------------------------


def _cmd_demo(args: argparse.Namespace) -> int:
    tier = "demo"
    return _chain(
        tier,
        [
            ("synth", lambda: _synth(DEMO_SEED)),
            ("ingest", lambda: _ingest(tier)),
            ("build", lambda: _build(tier)),
            ("analyse", lambda: _analyse(tier, DEMO_BOOTSTRAP_DRAWS)),
            ("export", lambda: _export(tier)),
            ("recalculate", lambda: _recalculate(tier)),
            ("site", lambda: _site(tier)),
            ("planted_tests", lambda: _pytest(tier, "tests/planted")),
        ],
    )


def _cmd_official(args: argparse.Namespace) -> int:
    tier = "official"
    check = bool(args.check)
    return _chain(
        tier,
        [
            ("ingest", lambda: _ingest(tier)),
            ("build", lambda: _build(tier)),
            ("analyse", lambda: _call("analyse_official", tier=tier, check=check)),
        ],
    )


def _cmd_full(args: argparse.Namespace) -> int:
    tier = "full"
    source_state = _source_state()
    # The published receipt describes one run, so nothing of an earlier one stays.
    config.paths(tier).run_receipt.unlink(missing_ok=True)
    code = _chain(
        tier,
        [
            # A published run hashes every source file again.
            ("ingest", lambda: _ingest(tier, verify=True)),
            ("build", lambda: _build(tier)),
            ("analyse", lambda: _analyse(tier)),
            # Before the export, so that a failing test leaves site/data alone.
            ("code_tests", lambda: _pytest(tier, "tests/unit")),
            ("export", lambda: _export(tier)),
            ("recalculate", lambda: _recalculate(tier)),
            ("site", lambda: _site(tier)),
        ],
    )
    if code != 0:
        return code
    # The page quotes the receipt, so it is rendered again once that exists.
    return _publish_run_receipt(source_state) or _site(tier)


def _cmd_synth(args: argparse.Namespace) -> int:
    return _timed("demo", "synth", lambda: _synth(args.seed))


def _cmd_ingest(args: argparse.Namespace) -> int:
    return _timed(
        args.tier, "ingest", lambda: _ingest(args.tier, args.only, args.verify)
    )


def _cmd_build(args: argparse.Namespace) -> int:
    return _timed(args.tier, "build", lambda: _build(args.tier, args.select))


def _cmd_analyse(args: argparse.Namespace) -> int:
    return _timed(args.tier, "analyse", lambda: _analyse(args.tier, args.draws))


def _cmd_export(args: argparse.Namespace) -> int:
    return _timed(args.tier, "export", lambda: _export(args.tier))


def _cmd_recalculate(args: argparse.Namespace) -> int:
    return _timed(args.tier, "recalculate", lambda: _recalculate(args.tier))


def _cmd_site(args: argparse.Namespace) -> int:
    return _timed(args.tier, "site", lambda: _site(args.tier))


def _cmd_check(args: argparse.Namespace) -> int:
    return _call("check", only=args.only)


def _cmd_mutate(args: argparse.Namespace) -> int:
    return _call("mutate", only=args.only)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="headwind",
        description=(
            "Rebuild the Headwind analysis. Tiers: demo (synthetic data), "
            "official (real EUROCONTROL and METAR files, no flights), "
            "full (official plus the local OpenSky flight files)."
        ),
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(
        name: str, handler: Callable[[argparse.Namespace], int], summary: str
    ) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=summary, description=summary)
        command.set_defaults(handler=handler)
        return command

    def add_tier(command: argparse.ArgumentParser, default: str | None = None) -> None:
        command.add_argument(
            "--tier",
            choices=config.TIERS,
            required=default is None,
            default=default,
            help="data tier" + (f" (default: {default})" if default else ""),
        )

    add(
        "demo",
        _cmd_demo,
        "Synthetic tier end to end: synth, ingest, build, analyse, export, "
        "recalculate, site, planted tests. Writes only under data/demo/.",
    )
    official = add(
        "official",
        _cmd_official,
        "Official tier: ingest the committed reference files, build without "
        "flight models, run the official analyses.",
    )
    official.add_argument(
        "--check",
        action="store_true",
        help="compare the result files with the committed ones in site/data",
    )
    add(
        "full",
        _cmd_full,
        "Full tier: ingest, build, analyse, code tests, export, recalculate, site, "
        "then publish the run receipt. Needs the local flight files.",
    )
    synth = add(
        "synth", _cmd_synth, "Write the seeded synthetic world under data/demo/."
    )
    synth.add_argument(
        "--seed", type=int, default=DEMO_SEED, help="default: %(default)s"
    )
    ingest = add(
        "ingest",
        _cmd_ingest,
        "Verify source files against the lock and convert them to bronze Parquet.",
    )
    add_tier(ingest)
    ingest.add_argument(
        "--only", metavar="YYYY-MM", help="flight ingest of a single month"
    )
    ingest.add_argument(
        "--verify",
        action="store_true",
        help="rehash every file, including those the manifest already accepts",
    )
    build = add("build", _cmd_build, "Run dbt build on the tier's target.")
    add_tier(build)
    build.add_argument("--select", metavar="SELECTOR", help="dbt node selector")
    analyse = add(
        "analyse", _cmd_analyse, "Run the analyses on the tier's built database."
    )
    add_tier(analyse)
    analyse.add_argument(
        "--draws",
        type=int,
        metavar="N",
        help="bootstrap draws (default: the registered value)",
    )
    export = add(
        "export", _cmd_export, "Write the result files from marts and analysis results."
    )
    add_tier(export)
    recalculate = add(
        "recalculate",
        _cmd_recalculate,
        "Compute the published gaps again in one plain SQL query and compare.",
    )
    add_tier(recalculate, default="full")
    site = add("site", _cmd_site, "Render the static site from result files.")
    add_tier(site, default="full")
    check = add("check", _cmd_check, "Run the local quality gate.")
    check.add_argument("--only", metavar="NAME", help="run a single check")
    mutate = add(
        "mutate",
        _cmd_mutate,
        "Break one rule at a time on a copy of the demo tier and require the "
        "named test to fail.",
    )
    mutate.add_argument("--only", metavar="ID", help="run a single mutation, e.g. M0")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    handler: Callable[[argparse.Namespace], int] = args.handler
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
