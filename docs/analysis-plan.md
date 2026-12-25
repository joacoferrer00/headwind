# Headwind analysis plan

Tagged `analysis-plan-v1` before results. `analysis/prereg.toml` mirrors it for the code. Later changes go to `docs/deviations.md`, dated.

## Timing and prior exposure

This plan was written after auditing the outputs of the previous version of this project, whose defects motivated the redesign, and before computing any metric defined here. The commit history timestamps it. Already seen:

- The old headline (r = 0.296 across 20 hubs, built on two invalid scores).
- Official 2019 to 2022 movements per airport, their 2022 over 2019 ratios, the count of airport-months per load band and its split by calendar month.
- One month of flights (April 2020) profiled for schema, null rates, capture and the spread of flight duration within routes.
- Row counts, distinct days, null-origin counts and date ranges of three monthly flight files (2020-04, 2021-05, 2022-08), read for a conversion timing test, and the number of April 2020 rows that change calendar day under a non-UTC clock setting.
- Fog and thunderstorm hours at one station in 2019, and per-airport totals of 2019 flow-management delay.

No weather-to-flight contrast, weather-to-delay join or new correlation had been computed.

## Questions

Central: how many more minutes do flights spend in the air when they land in bad weather at one of Europe's 20 busiest airports, measured against the same route in clear weather that month, and is that gap smaller in months when the airport handled under half of its baseline traffic?

Secondary, from the first version: did airports that absorbed weather better before 2020 get their traffic back faster? At 20 airports this test has 25% power for a true correlation of 0.3, so it cannot lead.

Every estimate here is a comparison between groups of flights. The design leaves upper winds, origin weather and traffic mix only partly controlled, so results are worded as gaps and associations.

## Data, benchmark and airports

- Flights: OpenSky flight list (Zenodo 7923702), 2019 to 2022, used for tracked time within routes and for the capture audit, never for traffic levels.
- External benchmark: EUROCONTROL daily IFR movements per airport and daily arrival ATFM delay by cause, committed unmodified with checksums.
- Weather: METAR observations from the Iowa Environmental Mesonet archive.
- Time: every day, hour, 6-hour block, month and ISO week is in UTC.

Outcome: tracked time from the first to the last message received from the aircraft, in minutes. The site calls it time in the air.

Airports: the 20 with the most IFR movements in 2019 among airports in EU-27, EFTA and UK states that report on at least 360 days of 2019 and whose 2019 months all lie between 0.2 and 5 times their median 2019 month. Ranks 21 to 25 form a reserve for a top-25 check. The rule uses 2019 data only. Run on the official file before this commit, it returns EDDF, EHAM, LFPG, EGLL, LEMD, EDDM, LEBL, LIRF, EGKK, LOWW, LSZH, EKCH, ENGM, EIDW, LIMC, ESSA, EBBR, EDDL, LFPO, LPPT, with reserve LGAV, LEPA, EGCC, EGSS, EFHK. OpenSky capture and METAR coverage are reported per airport, never used to select.

Baseline year: 2019, except Milan Malpensa in August to October, which takes 2018 because the 2019 Linate closure moved traffic there.

## Weather events

An airport-hour takes the worst report in that UTC hour, in this order:

| Class | Rule |
|---|---|
| thunderstorm | TS at the station (VCTS excluded) |
| snow_ice | moderate or heavy SN, any FZRA or FZDZ |
| low_visibility | visibility under 1,500 m |
| strong_wind | gust of 35 kt or more, or mean wind of 25 kt or more. Descriptive only: it moves with the upper wind that changes flight time |
| marginal | anything else short of benign: rain, mist, light snow, visibility under 8,000 m, gust of 25 to 34 kt. Excluded from both sides and counted |
| benign | visibility of 8,000 m or more, no weather code, gust under 25 kt |
| unknown | no report in the hour |

A flight's exposure is the worst class in the hour of last contact and the hour before. A day is classed in this order: adverse (at least 2 hours of one class between 05:00 and 21:59 UTC, the worst class when several qualify), unknown (over 10% of those hours without a report), marginal (at least 2 of those hours adverse or marginal), benign. Airport-years with over 10% unknown hours leave the weather analyses and are listed.

A class (thunderstorm, snow_ice, low_visibility) enters the pooled estimates only if all three hold:

1. Validation: its days carry at least 3 times their share of arrivals in weather-coded ATFM delay minutes (codes W and D), and delay per arrival rises from benign to marginal to adverse days.
2. At least 20 treated weeks: distinct ISO weeks with an arrival exposed to that class in a cell that also holds a control flight. This counts exposure and uses no outcome.
3. Wind check: the same estimator on departures from the airport returns under 0.5 min in absolute value. A larger value points to upper winds, or to ground time inside the tracked time, moving the outcome.

Eligibility is computed once, on the primary thresholds and the 20 study airports: rule 1 over all 48 months, rules 2 and 3 in the high-load band. The resulting class set is frozen and reused in every band and every variant. Control days are always defined on the primary thresholds, and adverse hours for the control rule include all four classes, eligible or not. An alternative that cannot be estimated counts as not holding. Failing classes are published as descriptive.

## Design shared by the flight estimates

- Unit: arrival with both endpoints resolved, first and last altitude within 1,000 m of airport elevation, and duration between 15 minutes and 16 hours. Duration must also lie between 0.6 times the route median and the larger of 1.8 times the route median and the median plus 60 minutes, so a long hold on a short route stays in. The outcome is winsorised at the route p1 and p99.
- Cell: directed route x year-month x 6-hour UTC arrival block.
- Treated: exposure in a pooled class. Control: benign exposure on a day with no adverse hour at that airport. Arrivals with benign exposure on a day with an adverse hour are left out of both sides and counted.
- Estimator: within-cell mean difference weighted by n1 n0 / (n1 + n0), equal to OLS with cell fixed effects.
- Uncertainty: cluster-robust variance by ISO week across all airports, t interval with degrees of freedom from treated weeks. A sum or difference of estimates takes its variance from the per-week scores of all its terms combined, because one week can feed several terms. A week-block bootstrap (500 draws) runs on the primary specification of P and L, and the wider interval decides.
- Load band per airport-month: official movements over the same month of the baseline year. High: 0.80 or more, and every month of 2019. Low: under 0.50. Mid: between.
- Smallest effect of interest: 0.5 min per arrival in bad weather, which is 5 aircraft-hours for every 600 arrivals that land in it.

## Analyses and decision rules

Two confirmatory tests run in fixed order: L is read only if P is "yes". Everything else is descriptive.

| ID | Estimand | Decision rule |
|---|---|---|
| P | Pooled gap in high-load months: tracked time of arrivals exposed to an eligible class against control arrivals of the same cell | Yes: estimate of 0.5 min or more, interval above 0, placebo passes, and it holds in at least 3 of 4 alternatives. Negligible: interval inside -0.5 to 0.5. Otherwise inconclusive, with one recorded reason: no eligible class, placebo, alternatives, negative (interval entirely below 0), or straddles threshold (any other interval) |
| L | Class-standardised difference in the gap between high-load and low-load months: D = sum over classes of w_k x (gap at high load minus gap at low load). A class takes part when it is eligible and, on routes with a contributing cell in both bands, has at least 20 treated weeks at high load and at least 10 at low load. w_k is the class's share of treated high-load arrivals among those classes | Not assessable with fewer than two such classes. Yes: D of 0.5 min or more, interval above 0, and it holds in at least 3 of 4 alternatives. No: interval inside -0.5 to 0.5. Otherwise inconclusive. Each class difference and the mid-load value are published; the mid-load value has no role in the rule |
| G | All-cause ATFM arrival delay per arrival, adverse against benign days, same airport and year-month. Blank delay cells count as zero when arrivals exist | Descriptive, same estimator and clusters |
| H | Per-airport gap in high-load months, shrunk toward the mean | Ranking published only if reliability (1 minus mean squared standard error over variance of estimates) is 0.5 or more. Below that, airports are reported as indistinguishable |
| Q | Pearson r between the per-airport gap measured on 2019-01 to 2020-02 only (sign flipped, unshrunk) and official 2022 movements over the baseline year. The shrunk version is reported beside it | Airports with fewer than 30 treated flights in that window drop out. Not assessable under 18 airports, or when reliability computed on those same pre-shock estimates is under 0.5. Yes: Fisher 95% interval excludes 0 and every leave-one-out r keeps the sign with absolute value of 0.3 or more. No: 90% interval inside -0.3 to 0.3, unreachable at n = 20. Otherwise inconclusive |
| R | Official monthly ratio to the same month of the baseline year, 2022 over baseline, trough, first month with trailing 3-month ratio at 0.8 | Descriptive |
| C | Capture: OpenSky resolved movements over official movements, per airport-month | Descriptive |

Placebo: the P contrast among control flights, with treatment defined by the weather at the same airport and hour 7 days later. It passes when its 95% interval lies inside -0.5 to 0.5 min and the P estimate minus the placebo estimate is 0.5 min or more.

"Holds" means same sign with the interval above 0. The four alternatives: lenient thresholds (visibility 3,000 m, VCTS and light snow count), strict thresholds (visibility 800 m), exposure from the arrival hour only, and 2019-01 to 2020-02 as the high-load window (for L: 2020-04 to 2021-03 as low load). The class set, the L class list and the weights w_k come from the primary specification in all four.

Reported sensitivity, outside the rules: exposure by adverse day, the unit of G; any benign arrival as control; top 1% of dates by adverse arrivals removed; top 25 airports; leave one airport out; recovery against 2018 and against the 2018 to 2019 mean.

## Coverage drift

ADS-B receiver coverage grew during 2019, so raw flight counts overstate recovery. Recovery and load use official counts only, and the capture ratio is published per airport and month. Flight estimates compare flights inside one month, where coverage level cancels. The filter funnel is published by airport, year and weather class, and a gap above 5 points between adverse and benign arrivals at any step is stated with its direction.

## Reported whatever the outcome

- P and L with estimate, interval, flights, cells and treated weeks. The placebo estimate and interval. Every class difference behind L.
- Every class with its validation statistics and departure check.
- The full sensitivity table, and Q with r, its interval and the leave-one-out range, unshrunk and shrunk.
- Official recovery beside the raw-count ratio per airport.

Limits:

- Cancelled, diverted and ground-held flights are invisible in tracked time, so the gap understates the full cost of bad weather.
- Tracked time runs from the first to the last message received. Where receivers hear the airport surface it can include taxi or de-icing time, and track coordinates are not kept to check this.
- Origin weather and upper winds are only partly controlled.
- Benign hours are defined by visibility, weather codes and wind. A low cloud base with good visibility counts as benign.
- The low-load band holds one winter (2020-11 to 2021-03) and two springs. L standardises by weather class and stays an association: low-load months also differ in fleet and carrier mix.
- Airports in one country shared travel rules, so 20 airports hold fewer than 20 independent points.
- With the 43 in-scope airports above 100,000 movements in 2019, power for a true correlation of 0.3 would rise from 25% to about 50%, and a "no" would become reachable about one time in four. A power of 80% needs about 85 airports. That extension is left unbuilt.

Headline sentences per verdict, and per reason when P is inconclusive, are fixed in `analysis/prereg.toml` with a placeholder for every number. They use comparative wording: more minutes than the same route in clear weather that month.
