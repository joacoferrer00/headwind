"""Q on small in-memory tables: the statistics, the drop-out rules and the rows."""

from __future__ import annotations

import math
from typing import Any

import duckdb
import numpy as np
import pytest
from scipy import stats

from headwind import config
from headwind.analysis import crossq, flights, inference, verdicts

PREREG = flights.load_prereg()
RULE = PREREG["crossq"]


def world(
    ratios: list[float], missing_2018: str | None = None
) -> duckdb.DuckDBPyConnection:
    """``mart_airport_month`` for airports A000, A001, ..., twelve months of 2022."""
    connection = config.connect(None)
    connection.execute(
        "create table mart_airport_month (icao varchar, year integer, "
        "official_movements bigint, baseline_movements bigint, "
        "movements_2018 bigint, movements_2019 bigint)"
    )
    for index, ratio in enumerate(ratios):
        icao = f"A{index:03d}"
        for month in range(12):
            before = None if icao == missing_2018 and month == 4 else 800
            connection.execute(
                "insert into mart_airport_month values (?, 2022, ?, 1000, ?, 1000)",
                [icao, round(1000 * ratio), before],
            )
    # A row of another year must not enter the 2022 ratio.
    connection.execute(
        "insert into mart_airport_month values ('A000', 2021, 1, 1000, 800, 1000)"
    )
    return connection


def gaps(
    estimates: list[float], se: float = 0.05, n_treated: float = 400.0
) -> list[crossq.AirportGap]:
    return [
        crossq.AirportGap(f"A{index:03d}", True, estimate, se, n_treated)
        for index, estimate in enumerate(estimates)
    ]


def stat(result: dict[str, Any], variant: str) -> dict[str, Any]:
    (row,) = [row for row in result["stats"] if row["variant"] == variant]
    return row


def test_correlation_matches_scipy_and_the_fisher_interval() -> None:
    rng = np.random.default_rng(3)
    x = rng.normal(size=20)
    y = 0.6 * x + rng.normal(size=20)
    found = crossq.correlation(x, y, 0.95, 0.90)
    assert found["n_airports"] == 20
    assert found["r"] == pytest.approx(stats.pearsonr(x, y).statistic)
    assert found["spearman"] == pytest.approx(stats.spearmanr(x, y).statistic)
    z, half = math.atanh(found["r"]), 1.959964 / math.sqrt(17)
    assert found["ci_yes"] == pytest.approx(
        (math.tanh(z - half), math.tanh(z + half)), abs=1e-6
    )
    assert found["ci_no"][0] > found["ci_yes"][0]  # the 90% interval is narrower
    left_out = [
        stats.pearsonr(np.delete(x, i), np.delete(y, i)).statistic for i in range(20)
    ]
    assert (found["loo_min"], found["loo_max"]) == pytest.approx(
        (min(left_out), max(left_out))
    )


def test_correlation_without_enough_points_is_unknown() -> None:
    two = crossq.correlation(np.array([1.0, 2.0]), np.array([2.0, 1.0]), 0.95, 0.90)
    assert math.isnan(two["r"]) and math.isnan(two["loo_min"])
    flat = crossq.correlation(np.ones(5), np.arange(5.0), 0.95, 0.90)
    assert math.isnan(flat["r"]) and math.isnan(flat["spearman"])


def test_a_smaller_gap_with_a_faster_recovery_is_a_positive_r() -> None:
    estimates = [1.0 + 0.2 * index for index in range(20)]
    ratios = [0.95 - 0.01 * index + 0.004 * (index % 3) for index in range(20)]
    result = crossq.analyse(world(ratios), gaps(estimates), PREREG)

    row = result["stats"][0]
    assert (row["variant"], row["decides"]) == (RULE["x"], True)
    assert row["n_airports"] == 20
    x = -np.asarray(estimates)  # the sign is flipped: a smaller gap is a larger x
    assert row["r"] == pytest.approx(stats.pearsonr(x, np.asarray(ratios)).statistic)
    assert row["r"] > 0.9
    assert (row["ci95_lo"], row["ci95_hi"]) == pytest.approx(
        inference.fisher_interval(row["r"], 20, 0.95)
    )
    assert (row["ci90_lo"], row["ci90_hi"]) == pytest.approx(
        inference.fisher_interval(row["r"], 20, 0.90)
    )
    assert row["reliability"] == pytest.approx(
        inference.shrink(estimates, [0.05] * 20).reliability
    )
    assert row["verdict"] == result["verdict"] == "yes"
    assert row["direction"] == result["direction"] == "as_asked"

    point = result["points"][0]
    assert point["x"] == -1.0 and point["y"] == pytest.approx(0.95)
    assert point["y_2018"] == pytest.approx(0.95 / 0.8)
    assert point["y_mean"] == pytest.approx(0.95 / 0.9)
    assert result["window"] == RULE["window"]


def test_a_yes_on_a_negative_r_names_the_opposite_direction() -> None:
    estimates = [1.0 + 0.2 * index for index in range(20)]
    # Airports with a larger gap stand higher: the reverse of what Q asks.
    ratios = [0.75 + 0.01 * index + 0.004 * (index % 3) for index in range(20)]
    result = crossq.analyse(world(ratios), gaps(estimates), PREREG)
    assert result["stats"][0]["r"] < -0.9
    assert (result["verdict"], result["direction"]) == ("yes", "opposite")
    assert crossq.direction(0.2) == "as_asked"
    assert crossq.direction(-0.2) == "opposite"
    assert crossq.direction(0.0) is None and crossq.direction(float("nan")) is None


def test_the_class_standardised_row_is_reported_when_its_gaps_are_passed() -> None:
    estimates = [1.0 + 0.2 * index for index in range(20)]
    ratios = [0.95 - 0.01 * index + 0.004 * (index % 3) for index in range(20)]
    # The standardised gaps turn the order round at the first three airports,
    # and one airport is under the minimum in one of its classes.
    other = [*reversed(estimates[:3]), *estimates[3:]]
    standardised = gaps(other)
    standardised[19] = crossq.AirportGap(
        "A019", True, other[19], 0.05, RULE["min_treated"] - 1
    )
    reserve = crossq.AirportGap("A020", False, 9.0, 0.05, 400.0)
    result = crossq.analyse(
        world([*ratios, 0.99]),
        [*gaps(estimates), reserve],
        PREREG,
        [*standardised, reserve],
    )
    assert [row["variant"] for row in result["stats"]] == [
        RULE["x"],
        *RULE["reported"],
        crossq.STANDARDISED,
    ]
    row = stat(result, crossq.STANDARDISED)
    assert not row["decides"] and row["n_airports"] == 19  # study airports only
    x = -np.asarray(other[:19])
    assert row["r"] == pytest.approx(
        stats.pearsonr(x, np.asarray(ratios[:19])).statistic
    )
    assert row["verdict"] in verdicts.Q_VERDICTS
    # The answer to Q is the registered row, whatever the added row reads.
    assert result["verdict"] == stat(result, RULE["x"])["verdict"]
    assert result["points"][0]["x_standardised"] == pytest.approx(-other[0])
    assert result["points"][19]["x_standardised"] is None
    assert result["points"][20]["x_standardised"] is None  # reserve
    plain = crossq.analyse(world(ratios), gaps(estimates), PREREG)
    assert all(point["x_standardised"] is None for point in plain["points"])


def test_reported_rows_follow_the_registered_list() -> None:
    estimates = [1.0 + 0.2 * index for index in range(20)]
    ratios = [0.95 - 0.01 * index + 0.004 * (index % 3) for index in range(20)]
    reserve = crossq.AirportGap("A020", False, 9.0, 0.05, 400.0)
    result = crossq.analyse(world([*ratios, 0.99]), [*gaps(estimates), reserve], PREREG)
    assert [row["variant"] for row in result["stats"]] == [
        RULE["x"],
        *RULE["reported"],
    ]
    # Only the first row answers Q; the reported rows carry what the same rule
    # gives on their own sample.
    assert [row["decides"] for row in result["stats"]] == [
        True,
        False,
        False,
        False,
        False,
    ]
    assert all(row["verdict"] in verdicts.Q_VERDICTS for row in result["stats"])
    assert result["verdict"] == stat(result, RULE["x"])["verdict"]
    for name in ("base_2018", "base_mean"):
        assert stat(result, name)["verdict"] == result["verdict"]
    assert stat(result, "top25")["n_airports"] == 21
    assert stat(result, "top25")["r"] < stat(result, "unshrunk")["r"]
    # Both base years rescale every airport by one factor here: r is unchanged.
    for name in ("base_2018", "base_mean"):
        assert stat(result, name)["r"] == pytest.approx(stat(result, "unshrunk")["r"])
    shrunk = inference.shrink(estimates, [0.05] * 20).shrunk
    assert result["points"][3]["x_shrunk"] == pytest.approx(-float(shrunk[3]))
    assert result["points"][20]["x_shrunk"] is None  # reserve: outside the shrinkage
    assert result["points"][20]["role"] == "reserve"


@pytest.mark.parametrize(
    ("n_airports", "se", "expected"),
    [
        (RULE["min_airports"], 0.05, "yes"),
        (RULE["min_airports"] - 1, 0.05, "not_assessable"),
        # Standard errors as large as the spread of the estimates: reliability under 0.5.
        (20, 1.2, "not_assessable"),
    ],
)
def test_too_few_airports_or_noisy_estimates_are_not_assessable(
    n_airports: int, se: float, expected: str
) -> None:
    estimates = [1.0 + 0.2 * index for index in range(n_airports)]
    ratios = [0.95 - 0.01 * index + 0.004 * (index % 3) for index in range(n_airports)]
    result = crossq.analyse(world(ratios), gaps(estimates, se=se), PREREG)
    assert result["verdict"] == expected
    assert result["stats"][0]["r"] > 0.9  # r is reported whatever the verdict
    # The row keeps the sign of its r. The result names a direction only when
    # the deciding row can be read.
    assert result["stats"][0]["direction"] == "as_asked"
    assert result["direction"] == (None if expected == "not_assessable" else "as_asked")


def test_airports_under_the_treated_minimum_drop_out() -> None:
    estimates = [1.0 + 0.2 * index for index in range(19)]
    ratios = [0.95 - 0.01 * index + 0.004 * (index % 3) for index in range(19)]
    listed = gaps(estimates)
    listed[0] = crossq.AirportGap("A000", True, 1.0, 0.05, RULE["min_treated"] - 1)
    listed[1] = crossq.AirportGap("A001", True, None, None, 0.0)
    result = crossq.analyse(world(ratios), listed, PREREG)
    assert result["stats"][0]["n_airports"] == 17
    assert result["stats"][0]["airports"][0] == "A002"
    assert result["verdict"] == "not_assessable"
    assert result["points"][0]["x"] is None
    assert result["points"][0]["reason"] == "under_min_treated"
    assert result["points"][0]["y"] == pytest.approx(0.95)
    assert result["points"][2]["reason"] is None


def test_a_base_year_with_a_missing_month_gives_no_ratio() -> None:
    estimates = [1.0 + 0.2 * index for index in range(20)]
    ratios = [0.95 - 0.01 * index + 0.004 * (index % 3) for index in range(20)]
    result = crossq.analyse(world(ratios, missing_2018="A005"), gaps(estimates), PREREG)
    assert result["points"][5]["y_2018"] is None
    assert result["points"][5]["y"] == pytest.approx(ratios[5], abs=1e-3)
    assert stat(result, "base_2018")["n_airports"] == 19
    assert stat(result, "base_mean")["n_airports"] == 19
    assert stat(result, "unshrunk")["n_airports"] == 20
