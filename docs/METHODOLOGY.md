# Methodology

How the numbers are computed, in plain language. The binding definitions and decision rules are in the [analysis plan](analysis-plan.md), changes to it in [deviations.md](deviations.md), and source facts in [DATA.md](DATA.md).

## Order of the plan and the results

All times are local (UTC+1) on 2026-12-24. The analysis plan was committed at 13:50 and tagged with its mirror `prereg.toml` at 15:05. The full database was built at 17:16, the code that reads it reached GitHub at 18:06, and the first full result files were written at 18:15. The rows then in the deviations log were written at 18:11, and committed and pushed together with the results at 20:20.

What a reader can check: neither the plan nor its mirror has changed since the tag, and GitHub shows the push of 18:06. The rest rests on commit times and file times of one machine, by one author. The plan itself lists what had been seen before it was written.

## What is measured

The outcome is tracked time: minutes from the first to the last message received from an aircraft. The site calls it time in the air. It can include some time on the surface where receivers hear it, and it cannot show flights that were cancelled or held on the ground.

## What a cell is

A cell is one route in one direction, in one month, arriving in the same 6-hour block of the day (UTC). Inside a cell, some flights landed in bad weather (treated) and others landed in clear weather on a day with no bad weather at that airport (control). Only cells that hold both kinds take part. Arrivals in marginal weather, and clear-hour arrivals on a bad day, sit on neither side.

The weather of an arrival is that of the hour of its last message and the hour before, so exposure is read at the actual landing. A flight held in the air lands later, and its own delay can move it into or out of a bad hour. The size of that effect is not measured here. The registered version that reads the landing hour alone gives 2.8 (2.4 to 3.2) and shares the problem. The whole-day version (`day_exposure`) gives 1.2 (0.9 to 1.5): it depends on the landing hour only for flights that cross midnight, and it also counts the clear hours of bad days, so the two readings differ in more than this. A version with exposure at the expected landing time (first message plus the usual time of the route) has not been run.

Of 4,631,433 filtered arrivals at the study airports, 942,212 sit in a cell that holds both kinds and enter a pooled comparison. `meta.json` `sample_by_band` counts every group per load band: treated by class, control, marginal, and clear-hour arrivals on a bad day.

## The estimate

In each cell, take the mean time of the treated flights minus the mean time of the control flights. The published gap is the weighted average of those differences:

```
gap = sum_c w_c * (mean_treated_c - mean_control_c) / sum_c w_c,    w_c = n1_c * n0_c / (n1_c + n0_c)
```

where `n1_c` and `n0_c` are the treated and control flights of cell `c`. A cell counts for more when it holds many flights of both kinds. The result equals a regression of time on a bad-weather indicator with one fixed effect per cell, so route length, season and time of day cancel inside each cell. It is computed in numpy, and a unit test compares it with a plain SQL computation on generated data.

The comparison between busy and quiet months is standardised by weather class: each class difference gets a fixed weight, its share of the treated busy-month arrivals, and only routes with a contributing cell in both periods take part. The routes are chosen per class (a route needs a cell with that class and a control flight in both periods), and the weights are counted on those routes: low visibility 0.76, thunderstorm 0.24.

Busy months lie before the pandemic and after it, and quiet months inside it, so the busy-minus-quiet difference (D, the figure behind test L in the [decision rules](#decision-rules)) compares periods that differ in traffic and in calendar time. Split at February 2020, the busy-month gap is 3.1 minutes before (95% interval 2.6 to 3.6) and 2.2 after (1.6 to 2.9). On routes flown in both, the class-standardised difference between the two busy periods is 0.8 (0.1 to 1.5), about half the size of D.

A narrower contrast leaves out the pre-pandemic months and sets the quiet months against the busy months after February 2020. It does not hold calendar time fixed: 130 of those 137 busy airport-months fall in 2022 and most quiet ones between April 2020 and June 2021, so the two sides still lie one to two years apart. The busy side is also selected, since only the 17 study airports that came back above 80% of their baseline are on it. The difference is 0.8 (0.1 to 1.4) with week clusters and -0.1 to 1.6 with month clusters, over 10 treated months. Against the busy months before the shock the difference is 1.9 (1.2 to 2.6). On this contrast thunderstorms alone still differ, 1.7 (0.8 to 2.7), and low visibility alone does not hold, 0.5 (-0.4 to 1.3). The gap also does not fall step by step with traffic: the pooled gap is 2.2 in the busy months after the shock and 2.2 (1.8 to 2.5) in the months between 50% and 80% of the baseline.

D is therefore read as a difference between mostly pre-pandemic busy months and pandemic quiet months. About half of it remains without the pre-pandemic months, with an interval that reaches 0 under the wider cluster. The rows of this split were added after the first results and have no role in a rule: the registered comparison and its verdict stand as the plan defined them.

## Why weeks are the cluster

One weather system reaches several airports in the same days, so flights are not independent observations. ISO weeks, pooled across all airports, are treated as the independent unit: the variance comes from the contribution of each week, and the interval uses a t distribution with degrees of freedom taken from the number of weeks that had a treated flight. A sum or difference of estimates combines the weekly contributions of all its terms before the variance is taken. The two confirmatory estimates are also resampled week by week, and the wider interval decides.

Independence between weeks is an assumption. The weekly scores of the busy-month gap correlate 0.31 with those of the following week (116 pairs of consecutive weeks), so the registered intervals are too narrow. A week also cuts across cells: a cell spans the four or five weeks of a month, and those weeks share its control flights. The calendar month is the narrowest cluster that never splits a cell. With it the busy-month gap is 2.8 (2.2 to 3.4) and D is 1.5 (0.7 to 2.3). Those intervals are 45% and 35% wider than the registered ones, still above 0, and the ones to read for these two figures. The weekly scores of D correlate less, 0.16 over 208 pairs. A month cluster is no guarantee of a wider interval: with 10 to 27 clusters the variance is itself a noisy estimate that tends to run low, so a month interval on the smaller contrasts, such as the 10 treated months of the busy months after February 2020, is a rough guide. These rows were added after the first results (`sensitivity.json`, `registered: false`). The registered intervals remain the ones that decide.

The bootstrap uses 500 draws and one seed, both fixed in the plan, so its bounds carry some simulation noise. With 5,000 draws the busy-month interval is 2.40 to 3.27 and that of D is 0.91 to 2.12, the same as the registered ones to two decimals (`more_bootstrap_draws`).

## Two checks on the weather reading

- **Placebo.** The same contrast among control flights, with treatment set by the weather at the same airport and hour 7 days later. A control flight whose later weather is marginal, snow or ice, or strong wind stays on the control side, and one whose later hour has no report is dropped. It passes when its 95% interval lies inside -0.5 to 0.5 minutes and the estimate exceeds the placebo by 0.5 minutes or more.
- **Departure check.** The same estimator on departures from the airport, per weather class. A value of 0.5 minutes or more in absolute terms points to upper winds, or to ground time inside the tracked time, and the class is left out of the pooled estimate and shown as descriptive.

What the two checks can show. The placebo catches anything that repeats at the same airport and hour a week apart: a weekly schedule, a seasonal pattern inside the month, a route mix that the cells miss. It is blind to whatever travels with the weather of the day itself, such as upper winds or a storm at the origin. The departure check looks at that second kind, on flights that leave the airport in the same weather.

Both have a soft edge here. The departure rule reads the point estimate. Thunderstorm departures came out at 0.47 minutes (0.19 to 0.75) in busy months, under the bound of 0.5 with an interval that crosses it, and at 0.66 in quiet months. Had the class failed, one eligible class would remain and test L would be not assessable. The registered placebo covers busy months. The same contrast in quiet months, added after the first results, is -0.42 minutes (-0.85 to -0.00). In the months in between it is -0.38 (-0.61 to -0.15), so outside busy months it does not read zero. The size does not depend on the control reading: with only later-benign flights as control the two are -0.36 (-0.75 to 0.02) and -0.36 (-0.59 to -0.12). In busy months the placebo reads zero on both sides of the shock, -0.04 (-0.45 to 0.36) up to February 2020 and 0.07 (-0.26 to 0.40) after. The plan leaves a busy-month figure unread when its placebo leaves the bound of -0.5 to 0.5. The quiet-month figure would not pass that check, and the rule of L has no placebo clause.

The direction matters. A placebo flight lands at the same airport, hour and weekday as the bad weather of a week later. For a pattern fixed by hour or weekday, the placebo then measures the bias of the gap itself, and the correction is the gap minus the placebo. A placebo below 0 in quiet months says that the quiet-month gap is too small and D too large. Built on the sample of L, with its classes and weights, the placebo difference is 0.6 (0.0 to 1.2), its lower end just above 0. D net of it is 0.9 (0.1 to 1.7). That remainder rests on thunderstorms: net of the placebo the difference is 1.8 (1.0 to 2.7) in thunderstorms and 0.6 (-0.4 to 1.7) in low visibility, which carries 0.76 of the weight. The contrast with the busy months after February 2020, net of its placebo, is -0.1 (-1.1 to 1.0), with 1.2 (-0.1 to 2.4) in thunderstorms and -0.5 (-1.8 to 0.8) in low visibility: with both limits applied together, these data cannot say whether a difference remains. All of these were added after the first results (`registered: false`), and the registered verdict of L is unchanged.

A class also has to pass a validation on official weather-coded delay and to hold at least 20 treated weeks. Strong wind is descriptive by design.

## Decision rules

| ID | Question | Rule |
|---|---|---|
| P | Is there a pooled gap in busy months? | Yes: 0.5 minutes or more, interval above 0, placebo passes, and it holds in at least 3 of 4 alternative definitions. Negligible: interval inside -0.5 to 0.5. Otherwise inconclusive, with one recorded reason |
| L | Is the gap smaller in quiet months? Read only if P is yes | Not assessable with fewer than two eligible classes. Yes: difference of 0.5 minutes or more, interval above 0, holds in at least 3 of 4 alternatives. No: interval inside -0.5 to 0.5. Otherwise inconclusive |
| G | Ground delay on adverse against benign days | Descriptive. An adverse day is one classed adverse for any of the four classes, snow or ice and strong wind included, and a day counts in proportion to its arrivals. It covers more weather than P |
| H | Gap per airport | Ranking published only if reliability is 0.5 or more |
| Q | Did airports with a smaller pre-2020 gap recover more traffic by 2022? | Yes: Fisher 95% interval of r excludes 0 and every leave-one-out r keeps the sign with size 0.3 or more. Either sign counts, and the result names the direction (`as_asked` or `opposite`). No: 90% interval inside -0.3 to 0.3. Otherwise inconclusive. Descriptive: one test outside the two confirmatory ones, with no adjustment for the rows reported beside it |
| R | Official traffic recovery | Descriptive |
| C | Share of official movements seen in the flight list | Descriptive |

A busy month has 0.80 or more of the baseline traffic (every month of 2019 counts); a quiet month has under 0.50.

A figure is published when both sides hold 30 flights or more. For a class-standardised figure, every class term has to meet that.

## Comparing airports

The pooled gap of an airport mixes two things: how often it gets fog or thunderstorms, and how large its gap is in each. `hubs.json` also gives the gap of each airport at the class weights of L, which holds the mix fixed. The two rankings agree (Spearman 0.95 over the 20 study airports, reliability 0.85).

By whole day, `hubs.json` holds two versions of the gap in the air. `air_day_*` counts days of all four adverse classes, the days of G, so it includes snow or ice and strong wind, the two classes that did not pass the departure check and can carry upper wind. `air_day_pooled_*` counts days of thunderstorms and low visibility alone, and `ground_day_pooled_*` gives the ground delay on those same days. The choice matters at airports with many windy days: London Heathrow reads 3.1 over the four classes and 0.1 (-1.4 to 1.6) over the two, Dublin 3.8 and 2.4 (1.0 to 3.8), and Lisbon 3.7 and 3.8 (2.0 to 5.6). The two-class columns were added after the first results.

Q correlates the pre-2020 gap with the level of 2022 traffic over 2019. It measures where traffic stood in 2022, with no measure of how fast it came back. The registered row gives r = -0.46 with the sign opposite to the question: airports with a smaller gap stood lower in 2022. With the class-standardised gap as X the correlation is -0.36 (-0.70 to 0.11) on 19 airports, which the same rule reads as inconclusive. The plan gives this test 25% power for a true correlation of 0.3 at 20 airports, which is why it cannot lead.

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
| `n_arrivals` | `meta.json` | `counts.arrivals_compared` | export.arrivals_compared: treated plus control arrivals of the pooled rows of penalty.json, summed over the three load bands (cells that hold both sides) |
| `min_effect` | `meta.json` | `operations_line` | analysis/prereg.toml [operations] |
| `ac_hours` | `meta.json` | `operations_line` | analysis/prereg.toml [operations] |
| `arr_ref` | `meta.json` | `operations_line` | analysis/prereg.toml [operations] |
