# Methodology

How the numbers are computed, in plain language. The binding definitions and decision rules are in the [analysis plan](analysis-plan.md), changes to it in [deviations.md](deviations.md), and source facts in [DATA.md](DATA.md).

## What is measured

The outcome is tracked time: minutes from the first to the last message received from an aircraft. The site calls it time in the air. It can include some time on the surface where receivers hear it, and it cannot show flights that were cancelled or held on the ground.

## What a cell is

A cell is one route in one direction, in one month, arriving in the same 6-hour block of the day (UTC). Inside a cell, some flights landed in bad weather (treated) and others landed in clear weather on a day with no bad weather at that airport (control). Only cells that hold both kinds take part. Arrivals in marginal weather, and clear-hour arrivals on a bad day, sit on neither side.

## The estimate

In each cell, take the mean time of the treated flights minus the mean time of the control flights. The published gap is the weighted average of those differences:

```
gap = sum_c w_c * (mean_treated_c - mean_control_c) / sum_c w_c,    w_c = n1_c * n0_c / (n1_c + n0_c)
```

where `n1_c` and `n0_c` are the treated and control flights of cell `c`. A cell counts for more when it holds many flights of both kinds. The result equals a regression of time on a bad-weather indicator with one fixed effect per cell, so route length, season and time of day cancel inside each cell. It is computed in numpy and checked against a single SQL query.

The comparison between busy and quiet months is standardised by weather class: each class difference gets a fixed weight, its share of the treated busy-month arrivals, and only routes with a contributing cell in both periods take part.

## Why weeks are the cluster

One weather system reaches several airports in the same days, so flights are not independent observations. ISO weeks, pooled across all airports, are treated as the independent unit: the variance comes from the contribution of each week, and the interval uses a t distribution with degrees of freedom taken from the number of weeks that had a treated flight. A sum or difference of estimates combines the weekly contributions of all its terms before the variance is taken. The two confirmatory estimates are also resampled week by week, and the wider interval decides.

## Two checks on the weather reading

- **Placebo.** The same contrast among control flights, with treatment set by the weather at the same airport and hour 7 days later. It passes when its 95% interval lies inside -0.5 to 0.5 minutes and the estimate exceeds the placebo by 0.5 minutes or more.
- **Departure check.** The same estimator on departures from the airport, per weather class. A value of 0.5 minutes or more in absolute terms points to upper winds, or to ground time inside the tracked time, and the class is left out of the pooled estimate and shown as descriptive.

A class also has to pass a validation on official weather-coded delay and to hold at least 20 treated weeks. Strong wind is descriptive by design.

## Decision rules

| ID | Question | Rule |
|---|---|---|
| P | Is there a pooled gap in busy months? | Yes: 0.5 minutes or more, interval above 0, placebo passes, and it holds in at least 3 of 4 alternative definitions. Negligible: interval inside -0.5 to 0.5. Otherwise inconclusive, with one recorded reason |
| L | Is the gap smaller in quiet months? Read only if P is yes | Not assessable with fewer than two eligible classes. Yes: difference of 0.5 minutes or more, interval above 0, holds in at least 3 of 4 alternatives. No: interval inside -0.5 to 0.5. Otherwise inconclusive |
| G | Ground delay on adverse against benign days | Descriptive |
| H | Gap per airport | Ranking published only if reliability is 0.5 or more |
| Q | Did airports with a smaller pre-2020 gap recover more traffic by 2022? | Yes: Fisher 95% interval of r excludes 0 and every leave-one-out r keeps the sign with size 0.3 or more. Either sign counts, and the page names the direction. No: 90% interval inside -0.3 to 0.3. Otherwise inconclusive |
| R | Official traffic recovery | Descriptive |
| C | Share of official movements seen in the flight list | Descriptive |

A busy month has 0.80 or more of the baseline traffic (every month of 2019 counts); a quiet month has under 0.50.

## Where each number comes from

Each placeholder of the registered sentences is filled from a value in a result file under `site/data/`. The table is printed from the `TRACE` registry of `headwind.export`.

| Placeholder | File | Key | Producer |
|---|---|---|---|
| `p_high` | `penalty.json` | `pooled.high.arrival.estimate` | flights.analyse, P: pooled gap of the eligible classes in high-load months at the study airports (mart_flights_at_hub) |
| `p_lo` | `penalty.json` | `pooled.high.arrival.ci_lo` | flights.block: the wider of the t interval clustered by ISO week and the week bootstrap |
| `p_hi` | `penalty.json` | `pooled.high.arrival.ci_hi` | flights.block, as p_lo |
| `l_high` | `penalty.json` | `l_standardised.high.arrival.estimate` | flights.l_combined: class-weighted gap in high-load months on routes with a contributing cell in both bands |
| `l_low` | `penalty.json` | `l_standardised.low.arrival.estimate` | flights.l_combined: the same routes and weights in low-load months |
| `d` | `penalty.json` | `l_standardised.difference.arrival.estimate` | flights.l_combined, L: sum over classes of weight x (high minus low) |
| `d_lo` | `penalty.json` | `l_standardised.difference.arrival.ci_lo` | flights.block: per-week scores of all terms combined, the wider of the t interval and the week bootstrap |
| `d_hi` | `penalty.json` | `l_standardised.difference.arrival.ci_hi` | flights.block, as d_lo |
| `pl` | `penalty.json` | `pooled.high.placebo.estimate` | flights.analyse, placebo: control arrivals, weather of the same hours 7 days later (mart_flights_at_hub.exposure_plus7d) |
| `pl_lo` | `penalty.json` | `pooled.high.placebo.ci_lo` | flights.block, t interval |
| `pl_hi` | `penalty.json` | `pooled.high.placebo.ci_hi` | flights.block, t interval |
| `n_hold` | `sensitivity.json` | `decision.P.holds` | flights.analyse: decision alternatives of P whose interval lies above 0, counted over the rows with role decision other than primary |
| `g` | `ground.json` | `pooled.high.estimate` | official.ground, G: all-cause ATFM arrival delay per arrival, adverse against benign days in high-load months (mart_airport_day) |
| `g_lo` | `ground.json` | `pooled.high.ci_lo` | official.ground, t interval |
| `g_hi` | `ground.json` | `pooled.high.ci_hi` | official.ground, t interval |
| `n_study` | `meta.json` | `counts.n_study` | dim_airport: airports with role study (int_airports_ranked) |
| `r_lo` | `recovery.json` | `summary.ratio_2022` | official.recovery, R: smallest annual ratio among the study airports (mart_airport_month), as a percentage |
| `r_hi` | `recovery.json` | `summary.ratio_2022` | official.recovery, R: largest annual ratio among the study airports, as a percentage |
| `k_raw` | `hubs.json` | `airports.ratio_opensky_raw_2022` | flights.capture, C: study airports whose raw 2022 count is above their 2019 count (mart_capture_month) |
| `n_arrivals` | `meta.json` | `counts.arrivals_analysed` | flights.sample_counts: arrivals at the study airports in mart_flights_at_hub |
| `min_effect` | `meta.json` | `operations_line` | analysis/prereg.toml [operations] |
| `ac_hours` | `meta.json` | `operations_line` | analysis/prereg.toml [operations] |
| `arr_ref` | `meta.json` | `operations_line` | analysis/prereg.toml [operations] |
