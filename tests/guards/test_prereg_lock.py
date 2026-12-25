"""The analysis plan and its mirror are frozen, and the mirror says what the plan says.

``analysis/prereg.lock`` holds the sha256 of ``analysis/prereg.toml`` and
``docs/analysis-plan.md``, in the format of ``sha256sum``. Both files are frozen
by the tag ``analysis-plan-v1``. A change after the tag needs a rewritten lock and
a dated entry in ``docs/deviations.md`` that quotes the first 12 characters of the
new checksum, in the same commit.

To rewrite the lock: ``sha256sum analysis/prereg.toml docs/analysis-plan.md >
analysis/prereg.lock`` (both files are stored with LF line endings).
"""

from __future__ import annotations

import csv
import hashlib
import re
import string
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "analysis" / "prereg.lock"
PREREG = "analysis/prereg.toml"
PLAN = "docs/analysis-plan.md"
DEVIATIONS = ROOT / "docs" / "deviations.md"
TAG = "analysis-plan-v1"

DATED_ROW = re.compile(r"^\| (\d{4}-\d{2}-\d{2}) \|", re.MULTILINE)
# Hex characters of a new checksum that its row in the deviations log quotes.
QUOTED_DIGITS = 12

VARIANT_IDS = {
    "primary",
    "lenient",
    "strict",
    "hour_only",
    "pre_shock_high",
    "calendar_low",
    "day_exposure",
    "control_any_benign",
    "drop_top1pct_dates",
    "top25",
    "leave_one_out",
    "base_year_recovery",
}
PLACEHOLDERS = {
    "p_high",
    "p_lo",
    "p_hi",
    "l_high",
    "l_low",
    "d",
    "d_lo",
    "d_hi",
    "pl",
    "pl_lo",
    "pl_hi",
    "g",
    "g_lo",
    "g_hi",
    "n_hold",
    "n_study",
    "r_lo",
    "r_hi",
    "k_raw",
    "n_arrivals",
    "min_effect",
    "ac_hours",
    "arr_ref",
}


def _sha256(relative: str) -> str:
    """sha256 of a file with LF line endings, whatever the checkout wrote."""
    content = (ROOT / relative).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


def _parse_lock(text: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in text.splitlines():
        if line.strip():
            digest, name = line.split(maxsplit=1)
            entries[name.strip().lstrip("*")] = digest
    return entries


def _git(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=False
    )


@pytest.fixture(scope="module")
def prereg() -> dict[str, Any]:
    return tomllib.loads((ROOT / PREREG).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def plan() -> str:
    return (ROOT / PLAN).read_text(encoding="utf-8")


# --- the lock ---------------------------------------------------------------


def test_lock_lists_the_plan_and_its_mirror_and_nothing_else() -> None:
    assert set(_parse_lock(LOCK.read_text(encoding="utf-8"))) == {PREREG, PLAN}


@pytest.mark.parametrize("relative", [PREREG, PLAN])
def test_file_matches_the_lock(relative: str) -> None:
    locked = _parse_lock(LOCK.read_text(encoding="utf-8"))[relative]
    found = _sha256(relative)
    assert found == locked, (
        f"{relative} changed after it was locked. If the change is intended, add a "
        f"dated entry to docs/deviations.md that quotes {found[:QUOTED_DIGITS]} and "
        f"put this line in analysis/prereg.lock: "
        f"{found}  {relative}"
    )


def _unlogged(tagged: dict[str, str], current: dict[str, str], log: str) -> list[str]:
    """Locked files that changed since the tag without a dated row for the change."""
    rows = [line for line in log.splitlines() if DATED_ROW.match(line)]
    return [
        name
        for name, digest in current.items()
        if tagged.get(name) != digest
        and not any(digest[:QUOTED_DIGITS] in row for row in rows)
    ]


def test_a_change_needs_a_row_that_quotes_its_checksum() -> None:
    old, new = {PLAN: "a" * 64}, {PLAN: "b" * 64}
    unrelated = "| 2026-12-24 | Another change. | Why. | None. |"
    assert _unlogged(old, old, "") == []
    assert _unlogged(old, new, unrelated) == [PLAN]
    assert _unlogged(old, new, f"New lock {'b' * 12}, in no dated row.") == [PLAN]
    logged = f"{unrelated}\n| 2027-01-02 | Lock {'b' * 12}. | Why. | None. |"
    assert _unlogged(old, new, logged) == []


def test_change_after_the_tag_is_logged_as_a_deviation() -> None:
    if _git("rev-parse", "-q", "--verify", f"refs/tags/{TAG}").returncode != 0:
        pytest.skip(f"tag {TAG} is not present in this clone")
    tagged = _git("show", f"{TAG}:analysis/prereg.lock")
    assert tagged.returncode == 0, f"{TAG} holds no analysis/prereg.lock"
    current = _parse_lock(LOCK.read_text(encoding="utf-8"))
    log = DEVIATIONS.read_text(encoding="utf-8")
    assert _unlogged(_parse_lock(tagged.stdout), current, log) == []


def test_deviations_log_is_a_dated_table() -> None:
    text = DEVIATIONS.read_text(encoding="utf-8")
    assert "Log opened on 2026-12-24." in text
    assert "| Date | What changed | Why | Effect on results |" in text
    entries = DATED_ROW.findall(text)
    assert entries == sorted(entries), "entries are kept in date order"
    assert all(entry >= "2026-12-24" for entry in entries)
    assert ("No entry so far." in text) == (not entries)


# --- the mirror says what the plan says -------------------------------------


def test_airport_lists_agree_in_plan_mirror_and_seed(
    prereg: dict[str, Any], plan: str
) -> None:
    selection = prereg["selection"]
    study, reserve = selection["study"], selection["reserve"]
    assert len(study) == selection["n_study"] == 20
    assert len(reserve) == selection["n_reserve"] == 5
    assert len(set(study) | set(reserve)) == 25
    assert f"it returns {', '.join(study)}, with reserve {', '.join(reserve)}." in plan
    seed = ROOT / "headwind_dbt" / "seeds" / "study_airports.csv"
    with seed.open(encoding="utf-8", newline="") as handle:
        rows = [(row["icao"], row["role"]) for row in csv.DictReader(handle)]
    assert rows == [(icao, "study") for icao in study] + [
        (icao, "reserve") for icao in reserve
    ]


def test_thresholds_are_the_ones_written_in_the_plan(
    prereg: dict[str, Any], plan: str
) -> None:
    weather, day, design = prereg["weather"], prereg["day"], prereg["design"]
    selection, eligibility = prereg["selection"], prereg["eligibility"]
    primary, lenient, strict = weather["primary"], weather["lenient"], weather["strict"]
    load, rule_l, crossq = prereg["load"], prereg["l"], prereg["crossq"]
    sentences = [
        f"at least {selection['min_days_reported']} days of 2019",
        f"between {selection['min_month_ratio']} and {selection['max_month_ratio']:g} "
        "times their median 2019 month",
        f"visibility under {primary['low_visibility_below_m']:,} m",
        f"gust of {primary['strong_wind_gust_kt']} kt or more, or mean wind of "
        f"{primary['strong_wind_mean_kt']} kt or more",
        f"visibility of {primary['benign_min_visibility_m']:,} m or more, no weather "
        f"code, gust under {primary['marginal_gust_kt']} kt",
        f"lenient thresholds (visibility {lenient['low_visibility_below_m']:,} m, "
        "VCTS and light snow count)",
        f"strict thresholds (visibility {strict['low_visibility_below_m']} m)",
        f"at least {day['min_hours']} hours of one class between "
        f"{day['window_first_hour_utc']:02d}:00 and {day['window_last_hour_utc']}:59 UTC",
        f"over {day['max_unknown_share']:.0%} of those hours without a report",
        f"over {weather['max_unknown_share_airport_year']:.0%} unknown hours",
        f"at least {eligibility['lift']:g} times their share of arrivals",
        f"At least {eligibility['treated_weeks']} treated weeks",
        f"under {eligibility['wind_check']} min in absolute value",
        f"within {design['track_tolerance_m']:,} m of airport elevation",
        f"between {design['duration_min_minutes']} minutes and "
        f"{design['duration_max_hours']} hours",
        f"between {design['route_median_lower_factor']} times the route median and "
        f"the larger of {design['route_median_upper_factor']} times the route median "
        f"and the median plus {design['route_median_upper_add_minutes']} minutes",
        f"route p{design['winsor_lower_percentile']} and "
        f"p{design['winsor_upper_percentile']}",
        f"{design['block_hours']}-hour UTC arrival block",
        f"High: {load['high']:.2f} or more, and every month of 2019. "
        f"Low: under {load['low']:.2f}",
        f"Smallest effect of interest: {design['min_effect']} min per arrival",
        f"{prereg['operations']['ac_hours']} aircraft-hours for every "
        f"{prereg['operations']['arr_ref']} arrivals",
        f"({prereg['inference']['bootstrap_draws']} draws)",
        f"at least {rule_l['treated_weeks_high']} treated weeks at high load and at "
        f"least {rule_l['treated_weeks_low']} at low load",
        f"{prereg['placebo']['lag_days']} days later",
        f"fewer than {crossq['min_treated']} treated flights",
        f"Not assessable under {crossq['min_airports']} airports",
        f"{crossq['window'][0]} to {crossq['window'][1]}",
        f"trailing {prereg['r']['trailing_months']}-month ratio at "
        f"{prereg['r']['recovered_ratio']}",
        f"a gap above {prereg['funnel']['survival_gap_points']} points",
    ]
    missing = [sentence for sentence in sentences if sentence not in plan]
    assert not missing, f"the plan does not hold: {missing}"
    assert prereg["p"]["min_estimate"] == design["min_effect"] == 0.5
    assert prereg["placebo"]["bound"] == prereg["placebo"]["min_margin"] == 0.5
    assert prereg["p"]["alternatives_required"] == rule_l["alternatives_required"] == 3
    assert len(prereg["decision_specs"]) == prereg["p"]["alternatives_total"] == 4
    assert prereg["inference"]["seed"] == 20261224
    assert prereg["baseline"]["overrides"] == [
        {
            "icao": "LIMC",
            "months": [8, 9, 10],
            "year": 2018,
            "reason": prereg["baseline"]["overrides"][0]["reason"],
        }
    ]
    calendar = prereg["decision_specs"][3]
    assert (
        f"{calendar['low_window'][0]} to {calendar['low_window'][1]} as low load"
        in plan
    )


def test_schemes_differ_only_where_the_plan_says(prereg: dict[str, Any]) -> None:
    weather = prereg["weather"]
    primary, lenient, strict = weather["primary"], weather["lenient"], weather["strict"]
    assert set(primary) == set(lenient) == set(strict)
    changed = {key for key in primary if lenient[key] != primary[key]}
    assert changed == {
        "low_visibility_below_m",
        "vicinity_thunderstorm_counts",
        "light_snow_counts",
    }
    assert {key for key in primary if strict[key] != primary[key]} == {
        "low_visibility_below_m"
    }
    assert weather["class_order"][:4] == weather["adverse_classes"]
    assert set(weather["candidate_classes"]) | set(
        weather["descriptive_classes"]
    ) == set(weather["adverse_classes"])
    assert (
        prereg["eligibility"]["control_adverse_classes"] == weather["adverse_classes"]
    )


def test_every_registered_variant_has_one_id(prereg: dict[str, Any]) -> None:
    ids = [prereg["primary"]["id"]]
    for spec in prereg["decision_specs"]:
        ids += sorted({spec["p_id"], spec["l_id"]})
    ids += [spec["id"] for spec in prereg["reported_specs"]]
    assert len(ids) == len(set(ids))
    assert set(ids) == VARIANT_IDS


def _templates(headlines: dict[str, Any]) -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in headlines.items():
        if isinstance(value, dict):
            flat.update({f"{key}.{inner}": text for inner, text in value.items()})
        else:
            flat[key] = value
    return flat


def test_a_headline_exists_for_every_verdict_and_reason(prereg: dict[str, Any]) -> None:
    headlines = prereg["headlines"]
    read_verdicts = [v for v in prereg["l"]["verdicts"] if v != "not_read"]
    assert list(headlines["p_yes"]) == [f"l_{verdict}" for verdict in read_verdicts]
    reasons = list(prereg["inconclusive_reasons"])
    assert reasons == [
        "no_eligible_class",
        "placebo",
        "alternatives",
        "negative",
        "straddles_threshold",
    ]
    assert list(headlines["p_inconclusive"]) == reasons
    assert prereg["p"]["verdicts"] == ["yes", "negligible", "inconclusive"]
    assert set(headlines) == {
        "s",
        "n",
        "second_line",
        "subhead",
        "operations_line",
        "p_negligible",
        "p_yes",
        "p_inconclusive",
    }
    # P yes: the shared sentence, then one sentence about the load contrast.
    for text in headlines["p_yes"].values():
        assert text.startswith(headlines["s"] + " ")
    # P inconclusive: the neutral sentence, then the reason. With no eligible
    # class there is no pooled figure to state.
    for reason, text in headlines["p_inconclusive"].items():
        assert text.startswith(headlines["n"] + " ") == (reason != "no_eligible_class")
    assert "{" not in headlines["p_inconclusive"]["no_eligible_class"]


def test_every_number_in_a_headline_is_a_known_placeholder(
    prereg: dict[str, Any],
) -> None:
    used: set[str] = set()
    for name, text in _templates(prereg["headlines"]).items():
        fields = {field for _, field, _, _ in string.Formatter().parse(text) if field}
        assert fields <= PLACEHOLDERS, (
            f"{name}: unknown placeholder {fields - PLACEHOLDERS}"
        )
        used |= fields
        rendered = text.format(**dict.fromkeys(fields, "X"))
        # Outside placeholders, the only digits are fixed words of the sentence.
        stripped = (
            rendered.replace("95% CI", "")
            .replace("2019 to 2022", "")
            .replace("In 2022", "")
            .replace("2019 level", "")
            .replace("of 4 alternative definitions, short of the 3 required", "")
        )
        assert not re.search(r"\d", stripped), f"{name}: a number is typed in"
    assert used == PLACEHOLDERS


def test_frozen_text_follows_the_public_text_rules() -> None:
    for relative in (PREREG, "docs/deviations.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "\u2014" not in text and "\u2013" not in text, relative
        assert "\r" not in text, relative
