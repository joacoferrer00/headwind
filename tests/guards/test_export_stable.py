"""Two exports of the same build give identical bytes.

The demo export runs twice on a throwaway copy of the demo tier, so the shared
tree and its database are only read.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from headwind import config

ROOT = Path(__file__).resolve().parents[2]
COPIED = (
    "analysis",
    "src",
    "headwind_dbt/models",
    "headwind_dbt/macros",
    "headwind_dbt/seeds",
    "headwind_dbt/dbt_project.yml",
    "headwind_dbt/profiles.yml",
    "data/sources.lock.json",
    "data/demo",
)


def _copy(target: Path) -> None:
    for name in COPIED:
        source, copy = ROOT / name, target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(
                source,
                copy,
                ignore=shutil.ignore_patterns("__pycache__", "raw", "site"),
            )
        elif source.exists():
            shutil.copy2(source, copy)


def test_two_demo_exports_are_identical(tmp_path: Path) -> None:
    if importlib.util.find_spec("headwind.export") is None:
        pytest.skip("headwind.export does not exist yet")
    demo = config.paths("demo")
    if not demo.database.exists() or not list(demo.site_data.glob("*.json")):
        pytest.skip("the demo tier is not built and exported (run headwind demo)")
    _copy(tmp_path)
    environment = os.environ | {
        "HEADWIND_ROOT": str(tmp_path),
        "PYTHONPATH": str(tmp_path / "src"),
    }
    results = tmp_path / demo.site_data.relative_to(config.root())
    outputs: list[dict[str, bytes]] = []
    for _ in range(2):
        shutil.rmtree(results)
        subprocess.run(
            [sys.executable, "-m", "headwind.cli", "export", "--tier", "demo"],
            cwd=tmp_path,
            env=environment,
            check=True,
        )
        outputs.append({path.name: path.read_bytes() for path in results.iterdir()})
    assert outputs[0]
    assert outputs[0] == outputs[1]
