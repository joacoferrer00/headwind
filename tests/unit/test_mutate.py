"""The mutation suite: its patches, its copy and what it counts as caught.

The suite itself (``headwind mutate``) builds the demo tier several times and is
not run here.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from headwind import config
from headwind.checks import mutate

DBT_TEST = "unique_int_flights_scoped_flight_id"


def mutation(pattern: str) -> mutate.Mutation:
    return mutate.Mutation("MX", "a defect", "rule.sql", pattern, "broken", ("t",))


def write(root: Path, name: str, text: str = "x") -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


def test_the_table_holds_the_seven_mandatory_mutations() -> None:
    assert [entry.id for entry in mutate.MUTATIONS] == [f"M{i}" for i in range(7)]


@pytest.mark.parametrize("entry", mutate.MUTATIONS, ids=lambda entry: entry.id)
def test_every_pattern_matches_the_tree_exactly_once(
    entry: mutate.Mutation, tmp_path: Path
) -> None:
    source = (config.root() / entry.path).read_text(encoding="utf-8")
    write(tmp_path, entry.path, source)
    mutate.apply_patch(tmp_path, entry)
    assert (tmp_path / entry.path).read_text(encoding="utf-8") != source


@pytest.mark.parametrize("text", ["nothing here", "rule rule"])
def test_a_patch_must_match_exactly_once(tmp_path: Path, text: str) -> None:
    write(tmp_path, "rule.sql", text)
    with pytest.raises(mutate.MutationError, match="not once"):
        mutate.apply_patch(tmp_path, mutation("rule"))
    assert (tmp_path / "rule.sql").read_text(encoding="utf-8") == text


def test_copy_leaves_real_data_and_databases_behind(tmp_path: Path) -> None:
    source, copy = tmp_path / "source", tmp_path / "copy"
    taken = [
        "tracked.py",
        "untracked.py",
        "data/demo/raw/flights/a.csv.gz",
        "data/demo/sources.lock.json",
        "headwind_dbt/dbt_packages/dbt_utils/dbt_project.yml",
    ]
    left = [
        "data/raw/flights/real.csv.gz",
        "data/bronze/flights/real.parquet",
        "data/headwind.duckdb",
        "data/demo/headwind.duckdb",
        ".venv/pyvenv.cfg",
    ]
    for name in [*taken, *left]:
        write(source, name)
    write(source, ".gitignore", "data/\n.venv/\ndbt_packages/\n")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(["git", "add", "tracked.py"], cwd=source, check=True)

    mutate.copy_tree(source, copy)

    assert [name for name in taken if not (copy / name).is_file()] == []
    assert [name for name in left if (copy / name).exists()] == []


@pytest.mark.parametrize(
    ("status", "code", "outcome"),
    [
        ("fail", 1, "fail"),
        ("pass", 0, "pass"),
        # A broken build or a test that could not run proves nothing.
        ("error", 1, "error"),
        (None, 1, "error"),
    ],
)
def test_only_a_failed_named_test_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str | None,
    code: int,
    outcome: str,
) -> None:
    def fake_dbt(copy: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        results = [
            {"unique_id": f"test.headwind_dbt.{DBT_TEST}.1a2b", "status": status}
        ]
        write(
            copy,
            "headwind_dbt/target/run_results.json",
            json.dumps({"results": results if status else []}),
        )
        return subprocess.CompletedProcess(list(arguments), code, "", "")

    monkeypatch.setattr(mutate, "_dbt", fake_dbt)
    assert mutate._outcome(tmp_path, DBT_TEST) == outcome


@pytest.mark.parametrize(
    ("line", "code", "outcome"),
    [
        ("FAILED tests/planted/t.py::test_gap[low] - assert", 1, "fail"),
        ("ERROR tests/planted/t.py::test_gap[low] - fixture", 1, "error"),
        ("1 passed", 0, "pass"),
    ],
)
def test_a_pytest_error_is_not_a_catch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    line: str,
    code: int,
    outcome: str,
) -> None:
    def fake_run(copy: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(arguments), code, line + "\n", "")

    monkeypatch.setattr(mutate, "_run", fake_run)
    assert mutate._outcome(tmp_path, "tests/planted/t.py::test_gap") == outcome


@pytest.fixture
def stubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A root with demo data, where only M3 goes uncaught."""
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    config.paths("demo").raw_flights.mkdir(parents=True)
    monkeypatch.setattr(mutate, "prepare_base", lambda base, selected: None)
    monkeypatch.setattr(
        mutate, "run_mutation", lambda base, copy, entry: entry.id != "M3"
    )
    return tmp_path


def test_receipt_reports_what_was_not_caught(stubbed: Path) -> None:
    assert mutate.run(None) == 1
    rows = json.loads(config.mutations_receipt().read_text(encoding="utf-8"))
    assert set(rows[0]) == {"id", "break", "expected_failing_test", "caught", "tier"}
    assert [row["id"] for row in rows if not row["caught"]] == ["M3"]
    assert len(rows) == len(mutate.MUTATIONS)


def test_a_single_mutation_leaves_the_receipt_alone(stubbed: Path) -> None:
    assert mutate.run("M0") == 0
    assert not config.mutations_receipt().exists()


def test_an_unknown_id_is_refused(stubbed: Path) -> None:
    assert mutate.run("M99") == mutate.UNKNOWN_MUTATION
