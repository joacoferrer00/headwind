"""Q: did airports that absorbed weather better before 2020 stand higher in 2022?

X is the per-airport pooled gap measured on the registered pre-shock window,
unshrunk, with its sign flipped (a smaller gap is a larger X). Y is the
official movements of the registered year over the baseline year: a level of
traffic, with no measure of speed. Airports under the registered number of
treated flights have no X and drop out.

The unshrunk row decides. The same statistics and the same rule on the shrunk
X, on the study plus reserve airports and on the two other base years are
reported beside it. r and its intervals are returned whatever the verdict.

The rule of "yes" accepts either sign of r (``docs/deviations.md``), so the
result names the direction: ``as_asked`` when airports with a smaller gap
stand higher (r above 0), ``opposite`` when they stand lower.

One more row is reported when the caller passes it: ``class_standardised``,
with X the gap standardised by weather class, so that the mix of weather an
airport gets does not enter the comparison between airports.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

import duckdb
import numpy as np
from numpy.typing import NDArray
from scipy import stats

from headwind.analysis import inference, verdicts

FloatArray = NDArray[np.float64]

# === mart reads: begin ======================================================
# Y per airport: official movements of one year over the baseline year (the
# override year where the seed has one), over 2018 and over the mean of 2018
# and 2019. A base year with a missing month gives no ratio.

RECOVERY_SQL: Final = """
select
    icao,
    sum(official_movements) / nullif(sum(baseline_movements), 0) as ratio_baseline,
    case
        when count(movements_2018) = count(*)
            then sum(official_movements) / nullif(sum(movements_2018), 0)
    end as ratio_2018,
    case
        when count(movements_2018) = count(*)
            then sum(official_movements)
                / nullif(sum(movements_2018 + movements_2019) / 2.0, 0)
    end as ratio_mean
from main.mart_airport_month
where year = {year}
group by icao
order by icao
"""

# === mart reads: end ========================================================

# Reported rows: name in crossq.reported -> (X is shrunk, study airports only, Y).
_REPORTED: Final[dict[str, tuple[bool, bool, str]]] = {
    "shrunk": (True, True, "ratio_baseline"),
    "top25": (False, False, "ratio_baseline"),
    "base_2018": (False, True, "ratio_2018"),
    "base_mean": (False, True, "ratio_mean"),
}


@dataclass(frozen=True)
class AirportGap:
    """The pooled gap of one airport on the pre-shock window, in minutes."""

    icao: str
    study: bool
    estimate: float | None  # None when it could not be estimated
    se: float | None
    n_treated: float


def pearson(x: FloatArray, y: FloatArray) -> float:
    """Pearson r, NaN under three points or when one side does not vary."""
    if len(x) < 3 or float(np.ptp(x)) == 0.0 or float(np.ptp(y)) == 0.0:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def correlation(
    x: FloatArray, y: FloatArray, yes_level: float, no_level: float
) -> dict[str, Any]:
    """r with its two Fisher intervals, Spearman and the leave-one-out range."""
    n = len(x)
    r = pearson(x, y)
    yes = inference.fisher_interval(r, n, yes_level)
    no = inference.fisher_interval(r, n, no_level)
    spearman = float("nan")
    if not np.isnan(r):
        spearman = float(stats.spearmanr(x, y).statistic)
    left_out = np.asarray(
        [pearson(np.delete(x, i), np.delete(y, i)) for i in range(n)], dtype=np.float64
    )
    known = left_out[~np.isnan(left_out)]
    complete = n >= 4 and len(known) == n
    return {
        "n_airports": n,
        "r": r,
        "ci_yes": yes,
        "ci_no": no,
        "spearman": spearman,
        "loo_min": float(known.min()) if complete else float("nan"),
        "loo_max": float(known.max()) if complete else float("nan"),
    }


STANDARDISED: Final = "class_standardised"


def direction(r: float) -> str | None:
    """``as_asked`` when r is above 0, ``opposite`` below, None when undefined.

    X is the gap with its sign flipped, so r above 0 means that airports with
    a smaller gap stand higher in the registered year, which is what Q asks.
    """
    if r > 0:
        return "as_asked"
    if r < 0:
        return "opposite"
    return None


def _row(
    variant: str,
    gaps: Sequence[AirportGap],
    recovery: dict[str, dict[str, float | None]],
    y_key: str,
    shrunk: bool,
    rule: dict[str, Any],
    decides: bool,
) -> dict[str, Any]:
    used = [
        gap
        for gap in gaps
        if gap.estimate is not None
        and gap.se is not None
        and gap.n_treated >= rule["min_treated"]
        and recovery.get(gap.icao, {}).get(y_key) is not None
    ]
    estimates = np.asarray([gap.estimate for gap in used], dtype=np.float64)
    errors = np.asarray([gap.se for gap in used], dtype=np.float64)
    shrinkage = inference.shrink(estimates, errors)
    x = -(shrinkage.shrunk if shrunk else estimates)
    y = np.asarray([recovery[gap.icao][y_key] for gap in used], dtype=np.float64)
    found = correlation(x, y, float(rule["yes_level"]), float(rule["no_level"]))
    # The registered rule is read on every row; ``decides`` marks the one that
    # answers Q, the others show what the same rule gives on a reported variant.
    verdict = verdicts.verdict_q(
        found["n_airports"],
        shrinkage.reliability,
        found["r"],
        found["ci_yes"],
        found["ci_no"],
        (found["loo_min"], found["loo_max"]),
        min_airports=rule["min_airports"],
        min_reliability=rule["reliability"],
        loo_min_abs_r=rule["loo_min_abs_r"],
        no_band=rule["no_band"],
    )
    return {
        "variant": variant,
        "decides": decides,
        "n_airports": found["n_airports"],
        "r": found["r"],
        "ci95_lo": found["ci_yes"][0],
        "ci95_hi": found["ci_yes"][1],
        "ci90_lo": found["ci_no"][0],
        "ci90_hi": found["ci_no"][1],
        "spearman": found["spearman"],
        "loo_min": found["loo_min"],
        "loo_max": found["loo_max"],
        "reliability": shrinkage.reliability,
        "verdict": verdict,
        "direction": direction(found["r"]),
        "airports": [gap.icao for gap in used],
        "x": [float(value) for value in x],
    }


def analyse(
    connection: duckdb.DuckDBPyConnection,
    gaps: Sequence[AirportGap],
    prereg: dict[str, Any],
    standardised: Sequence[AirportGap] | None = None,
) -> dict[str, Any]:
    """Q from the per-airport pre-shock gaps and the official recovery.

    Returns ``points`` (one per airport), ``stats`` (the deciding row first,
    then the reported rows), ``verdict`` and ``direction``. ``standardised``
    holds the class-standardised gap of the same airports; its ``n_treated``
    is the smallest treated count among the classes, so the registered
    minimum is asked of every class. It adds the row ``class_standardised``.
    """
    rule = prereg["crossq"]
    if (float(rule["yes_level"]), float(rule["no_level"])) != (0.95, 0.90):
        raise ValueError("the result columns are named for the 95% and 90% levels")
    recovery: dict[str, dict[str, float | None]] = {
        str(icao): {
            "ratio_baseline": baseline,
            "ratio_2018": against_2018,
            "ratio_mean": against_mean,
        }
        for icao, baseline, against_2018, against_mean in connection.execute(
            RECOVERY_SQL.format(year=int(prereg["r"]["annual_year"]))
        ).fetchall()
    }
    study = [gap for gap in gaps if gap.study]
    rows = [_row(rule["x"], study, recovery, "ratio_baseline", False, rule, True)]
    for name in rule["reported"]:
        shrunk, study_only, y_key = _REPORTED[name]
        rows.append(
            _row(
                name,
                study if study_only else gaps,
                recovery,
                y_key,
                shrunk,
                rule,
                False,
            )
        )
    if standardised is not None:
        rows.append(
            _row(
                STANDARDISED,
                [gap for gap in standardised if gap.study],
                recovery,
                "ratio_baseline",
                False,
                rule,
                False,
            )
        )
    shrunk_x: dict[str, float] = {}
    standardised_x: dict[str, float] = {}
    for row in rows:
        if row["variant"] == "shrunk":
            shrunk_x = dict(zip(row["airports"], row["x"], strict=True))
        if row["variant"] == STANDARDISED:
            standardised_x = dict(zip(row["airports"], row["x"], strict=True))
    points = []
    for gap in gaps:
        enough = (
            gap.estimate is not None
            and gap.se is not None
            and gap.n_treated >= rule["min_treated"]
        )
        ratios = recovery.get(gap.icao, {})
        points.append(
            {
                "icao": gap.icao,
                "role": "study" if gap.study else "reserve",
                "x": -float(gap.estimate or 0.0) if enough else None,
                "x_se": gap.se if enough else None,
                "x_shrunk": shrunk_x.get(gap.icao),
                "x_standardised": standardised_x.get(gap.icao),
                "n_treated": gap.n_treated,
                "y": ratios.get("ratio_baseline"),
                "y_2018": ratios.get("ratio_2018"),
                "y_mean": ratios.get("ratio_mean"),
                "reason": None if enough else "under_min_treated",
            }
        )
    for row in rows:
        del row["x"]
    return {
        "window": list(rule["window"]),
        "points": points,
        "stats": rows,
        "verdict": rows[0]["verdict"],
        # A row keeps the sign of its r whatever its verdict. The result has a
        # direction only when the deciding row can be read.
        "direction": (
            rows[0]["direction"] if rows[0]["verdict"] != "not_assessable" else None
        ),
    }
