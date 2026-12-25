"""UTC is pinned in every DuckDB session, in Python and in dbt.

Flight timestamps are TIMESTAMPTZ. Under any other session zone, days, hours,
6-hour blocks and ISO weeks would move, and the tiers would disagree.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import yaml

from headwind import config

ROOT = Path(__file__).resolve().parents[2]
# Built from two parts so this file does not match its own search.
CONNECT_CALL = "duckdb" + ".connect("


def _session_settings(connection: object) -> dict[str, object]:
    names = ", ".join(f"current_setting('{name}')" for name in config.DUCKDB_SETTINGS)
    row = connection.execute(f"select {names}").fetchone()  # type: ignore[attr-defined]
    return dict(zip(config.DUCKDB_SETTINGS, row, strict=True))


def test_in_memory_session_is_utc() -> None:
    with config.connect() as connection:
        settings = _session_settings(connection)
    assert settings["TimeZone"] == "UTC"
    assert settings["threads"] == config.DUCKDB_SETTINGS["threads"]
    assert settings["preserve_insertion_order"] is False


def test_tier_database_session_is_utc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HEADWIND_ROOT", str(tmp_path))
    for tier in config.TIERS:
        with config.connect(tier) as connection:
            assert _session_settings(connection)["TimeZone"] == "UTC"
        assert config.paths(tier).database.is_relative_to(tmp_path)
        with config.connect(tier, read_only=True) as connection:
            assert _session_settings(connection)["TimeZone"] == "UTC"


def test_late_evening_utc_flight_keeps_its_utc_day() -> None:
    """A last contact at 23:30 UTC belongs to that UTC day, in winter and summer."""
    with config.connect() as connection:
        row = connection.execute(
            """
            select
                cast(timestamptz '2020-01-15 23:30:00+00:00' as date),
                cast(timestamptz '2020-07-15 23:30:00+00:00' as date),
                hour(timestamptz '2020-07-15 23:30:00+00:00')
            """
        ).fetchone()
    assert row == (dt.date(2020, 1, 15), dt.date(2020, 7, 15), 23)


def test_every_dbt_target_carries_the_shared_settings() -> None:
    profile_path = ROOT / config.DBT_PROJECT_DIR / "profiles.yml"
    profile = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    outputs = profile["headwind_dbt"]["outputs"]
    assert set(outputs) == set(config.TIERS)
    for tier, target in outputs.items():
        assert target["settings"]["TimeZone"] == "UTC", tier
        # dbt-duckdb repeats `settings` on every cursor and applies
        # `config_options` once at connect. The temporary directory can only be
        # set before its first use, so it is the one value kept in the latter.
        assert target["config_options"] == {
            "temp_directory": config.DUCKDB_SETTINGS["temp_directory"]
        }, tier
        assert {
            **target["config_options"],
            **target["settings"],
        } == config.DUCKDB_SETTINGS, tier
        assert target["schema"] == "main", tier
        expected = config.paths(tier).database.relative_to(config.root()).as_posix()
        assert target["path"] == expected, tier
    # One literal in the file: the other targets reuse it through the anchor.
    assert profile_path.read_text(encoding="utf-8").count("TimeZone: 'UTC'") == 1


def test_only_config_opens_duckdb() -> None:
    offenders = [
        path.relative_to(ROOT).as_posix()
        for folder in ("src", "tests")
        for path in sorted((ROOT / folder).rglob("*.py"))
        if CONNECT_CALL in path.read_text(encoding="utf-8")
    ]
    assert offenders == ["src/headwind/config.py"]
