# headwind

[![Checks and site](https://github.com/joacoferrer00/headwind/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/joacoferrer00/headwind/actions/workflows/pages.yml)

Extra minutes in the air for flights landing in bad weather at 20 of Europe's busiest airports, 2019 to 2022. Built on one machine with DuckDB, dbt and a static site.

By Joaquin Ferrer ([github.com/joacoferrer00](https://github.com/joacoferrer00)).

This is a rebuild. The first version asked whether airports that handle bad weather well also recovered better after 2020: 20 airports carry little power to answer that, and its weather score mostly followed the length of the flights. This version asks a question the same data can answer, on corrected sources ([ADR 0006](docs/adr/0006-question-and-estimator.md), [what changed](#what-changed-from-the-first-version)).

## The question

How many more minutes do flights spend in the air when they land in bad weather at one of the 20 busiest airports in the EU, EFTA and the UK, measured against the same route in clear weather that month? And is that gap smaller in months when the airport handled under half of its baseline traffic?

A second question is kept from the first version, with its statistical limits stated: did airports that absorbed bad weather better before the pandemic stand higher in 2022?

The [analysis plan](docs/analysis-plan.md) fixes the definitions, decision rules and headline sentences. It was committed and tagged before the flight results were computed, on the same day; [the methodology](docs/METHODOLOGY.md#order-of-the-plan-and-the-results) gives the times and what backs them. Changes of reading are dated in [docs/deviations.md](docs/deviations.md).

<!-- FINDING BLOCK: start. Written from the exports of a full run. -->

## The finding

**Flights landing in bad weather at a busy European hub spent 2.8 more minutes in the air than the same route in clear weather that month (95% CI 2.4 to 3.3). On routes flown in both periods the gap was 2.8 minutes in busy months and 1.2 in months below half of baseline traffic (difference 1.5, 95% CI 0.9 to 2.1).** <!-- site/data/meta.json: headline -->

- **Bad weather** is a thunderstorm at the airport or visibility under 1,500 m, in the hour of landing or the hour before. Snow or ice and strong wind are reported apart. Rain and other marginal hours are left out of both sides.
- **Busy months** had at least 80% of the traffic of the same month of 2019. **Quiet months** had under 50%. The 2.8 and its interval are for busy months.

In 2022 the 20 airports stood at 62% to 92% of their pre-shock baseline by official counts. Raw crowdsourced counts would have put 7 of them above their 2019 level. <!-- site/data/meta.json: second_line -->

1. **The busy-month gap holds under every registered alternative.** 2.8 minutes (95% CI 2.4 to 3.3), from 45,980 bad-weather and 516,968 clear-weather arrivals over 108 weeks. Four alternative definitions give 2.2 (1.9 to 2.5) to 3.2 (2.7 to 3.6), each interval above 0. The same comparison with the weather of a week later reads 0.00 (-0.27 to 0.27). With calendar months as the cluster in place of weeks, an added check, the interval widens to 2.2 to 3.4. Limit: on departures it reads 0.23 (0.03 to 0.42), so a little of the gap may come from upper winds or ground time. Thunderstorms alone read 0.47 (0.19 to 0.75) on departures, close to the 0.5 at which the plan drops a kind of weather, and without them the plan could not have assessed the comparison in point 2.
   <!-- site/data/penalty.json: scope=pooled, band=high, role=arrival (estimate, ci_lo, ci_hi, n_treated, n_control, treated_weeks); scope=pooled and scope=thunderstorm, band=high, role=departure; scope=pooled, role=placebo. site/data/sensitivity.json: test=P, role=decision, variant=lenient and strict (estimate, ci_lo, ci_hi); test=P, variant=cluster_month -->
2. **Quiet months show a smaller gap.** On routes flown in both periods it was 2.76 minutes (95% CI 2.36 to 3.16) in busy months and 1.23 (0.81 to 1.65) in quiet ones: a difference of 1.53 (0.91 to 2.12; 0.7 to 2.3 with month clusters), from 47,941 bad-weather arrivals. Each of the two pooled kinds shows it: 1.96 (1.32 to 2.60) in thunderstorms and 1.39 (0.67 to 2.11) in low visibility. Snow or ice, reported apart, goes the other way: 1.1 in busy months and 2.3 in quiet ones.

   Read together: the registered rule returns "yes", and the added checks below cannot separate a traffic effect from the pandemic period. Three of them, added after the first results:

   - Against busy months of the same era (after February 2020) the difference is 0.76 (0.07 to 1.45), and -0.11 to 1.62 with month clusters. By kind it is 1.74 (0.79 to 2.69) in thunderstorms and 0.45 (-0.39 to 1.30) in low visibility.
   - Net of the same test with the weather of a week later, the full difference is 0.90 (0.06 to 1.75).
   - With both applied, same era and net of that test, it is -0.09 (-1.13 to 0.96).

   Limit of the comparison: the same test with the weather of a week later reads 0.00 in busy months and -0.42 (-0.85 to 0.00) in quiet ones, so part of the difference may be an artefact. The second and third checks above take that test off, on the routes and weights of this comparison.

   Limit of the reading: this is an association between periods. Every month from April 2020 to June 2021 was quiet at nearly all 20 airports and every month before March 2020 was busy at all of them, so whatever else changed with the pandemic moves with traffic. Split at February 2020, an added check, the busy-month gap is 3.1 before and 2.2 after. On routes flown in both, those two busy periods differ by 0.8 (0.1 to 1.5), about half the size of the 1.5.
   <!-- site/data/penalty.json: scope=l_standardised, role=arrival, band=high/low/difference (estimate, ci_lo, ci_hi, n_treated); scope=l_class:thunderstorm and l_class:low_visibility, band=difference; scope=snow_ice, role=arrival, band=high and low; scope=pooled, role=placebo, band=high and low. site/data/sensitivity.json: test=L, variant=cluster_month, high_after_shock_minus_low, high_after_shock_minus_low_cluster_month, high_after_shock_minus_low_thunderstorm, high_after_shock_minus_low_low_visibility, difference_net_of_placebo, high_after_shock_minus_low_net_of_placebo (estimate, ci_lo, ci_hi) and high_band_before_minus_after; test=P, variant=high_band_before_shock and high_band_after_shock. site/data/recovery.json: monthly (load_band) -->
3. **Ground delay is also lower in quiet months.** Ground delay (flow-management delay attributed to the arrival airport) was 3.5 minutes per arrival higher on days with bad weather of any kind, snow and strong wind included, than on clear days in busy months (95% CI 3.1 to 4.0; 1,065 bad-weather and 4,179 clear airport-days), against 0.2 (0.1 to 0.4; 696 and 3,103 airport-days) in quiet months. Each day counts for its arrivals. Limit: it covers all delay causes, by day, and is descriptive.
   <!-- site/data/ground.json: scope=pooled, band=high and low (estimate, ci_lo, ci_hi, n_adverse_days, n_benign_days) -->
4. **Airports differ widely.** After shrinking toward the mean, the busy-month gap runs from 0.2 minutes at Stockholm Arlanda to 5.7 at Barcelona, with a ranking reliability of 0.85. As measured, the two are 0.1 (95% CI -0.7 to 0.8) and 6.1 (4.9 to 7.3). Limit: each airport has its own mix of thunderstorms and low visibility, origin weather and traffic mix are only partly controlled, and several intervals overlap.
   <!-- site/data/hubs.json: role=study, icao ESSA and LEBL (penalty_shrunk, penalty_estimate, penalty_ci_lo, penalty_ci_hi); reliability -->

**Scale.** Over the 45,980 bad-weather arrivals of the busy months, the gap adds up to about 2,130 aircraft-hours in the air (95% CI 1,840 to 2,500). It covers only the arrivals that had a clear-weather flight to compare with.
<!-- site/data/penalty.json: scope=pooled, band=high, role=arrival, n_treated x (estimate, ci_lo, ci_hi) / 60 -->

**What an operator can take from this.** Airports absorb bad weather in different places. Comparing whole days, the ground figure with snow and strong wind included:

| Airport | Extra minutes in the air (95% CI) | Extra ground delay per arrival, minutes (95% CI) |
|---|---|---|
| Lisbon | 3.7 (2.2 to 5.2) | 12.6 (8.8 to 16.5) |
| Dublin | 3.8 (2.8 to 4.8) | 1.6 (0.9 to 2.4) |
| Milan Malpensa | 2.6 (2.0 to 3.1) | 0.3 (0.1 to 0.6) |

<!-- site/data/hubs.json: icao LPPT, EIDW, LIMC (air_day_estimate, air_day_ci_lo, air_day_ci_hi). site/data/ground.json: scope=LPPT, EIDW, LIMC, band=high (estimate, ci_lo, ci_hi) -->

These are busy months. The gaps have not been compared with additional ASMA time, the EUROCONTROL indicator of time lost close to the airport.

**The second question** has a thin answer. The correlation points the opposite way from the one asked: airports with a larger weather gap before the pandemic stood higher in 2022, r = -0.46 with the sign of the gap flipped (95% CI -0.75 to -0.02, 20 airports). It sits outside the two confirmatory tests and is unadjusted for them. Two of the versions reported beside it are inconclusive: -0.44 (-0.74 to 0.01) after shrinking, and -0.36 (-0.70 to 0.11) at a fixed mix of weather kinds. The interval treats 20 airports as independent, and a result that just clears zero in a test with 25% power tends to overstate the correlation.
<!-- site/data/original_question.json: stats, variant=unshrunk, shrunk and class_standardised (r, ci95_lo, ci95_hi, n_airports). Power: docs/analysis-plan.md -->

![Extra minutes in the air by kind of bad weather, busy and quiet months](docs/img/finding.svg)

Filled marks are busy months, hollow marks quiet ones, the diamond their difference; each line is a 95% interval. "Same routes" keeps the routes flown in both periods, as in point 2. `uv run headwind site` redraws this file.

**Rows processed.** 117,258,215 source flight rows, 14,368,502 flights touching the 25 study and reserve airports, 4,631,433 study arrivals. Every build runs dbt tests that reconcile those layers.
<!-- site/data/meta.json: counts.source_rows, counts.scoped_flights, counts.arrivals_analysed -->

<!-- FINDING BLOCK: end -->

## What changed from the first version

The first version (tag [`v1-bigquery`](https://github.com/joacoferrer00/headwind/tree/v1-bigquery)) reached a conclusion that its data could not support. Three defects drove the rebuild:

- Its weather score followed the length of an airport's flights. Flights are now compared within the same route, month and time of day ([ADR 0006](docs/adr/0006-question-and-estimator.md)).
- It read traffic levels from crowdsourced counts, which grow with receiver coverage. Levels now come from official counts ([ADR 0003](docs/adr/0003-official-counts-as-traffic-truth.md)).
- It described the flight data under the wrong licence. Flight rows now stay on the machine of whoever downloads them ([ADR 0002](docs/adr/0002-opensky-terms-and-three-tiers.md)).

## Live

- Site: https://joacoferrer00.github.io/headwind/
- Data model (dbt docs, built from the synthetic tier): https://joacoferrer00.github.io/headwind/dbt-docs/

## Architecture

```mermaid
flowchart LR
    subgraph sources [Sources]
        flights[OpenSky flight list]
        traffic[EUROCONTROL traffic and ATFM delay]
        metar[METAR observations]
        airports[OurAirports]
    end
    synth[Synthetic generator] -. demo tier .-> ingest
    flights --> ingest[Ingest: checksums, typed reads]
    traffic --> ingest
    metar --> ingest
    airports --> ingest
    ingest --> bronze[(Bronze Parquet)]
    subgraph dbt [dbt on DuckDB]
        staging[staging] --> intermediate[intermediate] --> marts[marts with contracts]
    end
    bronze --> staging
    marts --> analysis[Estimates and verdicts in numpy]
    analysis --> export[Exports in JSON]
    export --> site[Static site]
```

Everything runs on one machine: no warehouse, no hosted service, no account.

## Three tiers

The flight files may not be redistributed, so each tier states what a reader can rebuild and from what.

| Tier | Data | What you can reproduce | Where it runs |
|---|---|---|---|
| demo | Synthetic world from a seed, with known answers planted in it | The pipeline end to end, and that the estimates recover the planted truths | Any clone, and CI |
| official | The committed EUROCONTROL, METAR and OurAirports files, no flights | Airport selection, traffic recovery, weather validation and ground delay, compared with the committed results | Any clone, and CI |
| full | The official files plus the OpenSky flight files, downloaded by each user | Every published number | A local machine |

## Run it

Requires git and [uv](https://docs.astral.sh/uv/). Python and every dependency come from the lock file.

```bash
git clone https://github.com/joacoferrer00/headwind.git
cd headwind
uv sync --frozen

# The page with the real results, built from the committed result files
uv run headwind site               # open site/dist/index.html

# Every stage on synthetic data, no download, a few minutes
uv run headwind demo               # open data/demo/site/index.html

# The quality gate, a few minutes. It reads the demo database, so run demo first
uv run headwind check
```

The 3D page needs a web server: `uv run python -m http.server -d site/dist`, then `http://localhost:8000/approach/`. The dbt docs are added when the site is published, so their link is empty in a local build.

`uv run headwind official --check` rebuilds the official tier alone and compares it with the committed results.

### The full tier

```bash
uv run headwind full
```

- It downloads the 48 monthly flight files from Zenodo when they are absent (8.1 GB) and checks every file against its recorded checksum on every run. <!-- data/sources.lock.json: sizes of the flightlist files -->
- It needs about 14 GB of disk: the downloads, 2.2 GB of Parquet and a database of 4.0 GB after the published run. DuckDB is limited to 3 GB of memory. <!-- site/receipts/run.json: database_gb -->
- It ends by writing a run receipt under [site/receipts/](site/receipts/): commit, tool versions, rows per layer and minutes per stage.
- The flight files come under the OpenSky terms: non-profit research and education, no redistribution. Read [DATA_LICENSES.md](DATA_LICENSES.md) first.

## Engineering highlights

- **Typed ingest with checksums and a manifest.** Every file is matched to a lock entry, and readers never infer a type: [schemas.py](src/headwind/schemas.py), [ingest/](src/headwind/ingest/), [sources.lock.json](data/sources.lock.json).
- **Contracts on the marts.** Column names and types are enforced by dbt: [models/marts/](headwind_dbt/models/marts/).
- **Tests that reconcile layers.** Row counts are followed from the manifest to the arrival funnel: [headwind_dbt/tests/](headwind_dbt/tests/).
- **An independent check of the estimator.** The numpy result equals a plain SQL computation: [test_estimator.py](tests/unit/test_estimator.py).
- **Seeded defects.** 7 rules are broken one at a time on the demo tier, each paired in advance with the named test that has to fail: [mutate.py](src/headwind/checks/mutate.py), [mutations.json](site/receipts/mutations.json).
- **UTC pinned.** One connection helper and the dbt profile set the session zone, with a test on both: [config.py](src/headwind/config.py), [test_utc.py](tests/guards/test_utc.py).
- **An analysis plan written before the flight results, on the same day.** The tag `analysis-plan-v1` holds the rules, and [the methodology](docs/METHODOLOGY.md#order-of-the-plan-and-the-results) says what backs the order. The gate fails on an edit whose new checksum is missing from the deviations log: [analysis-plan.md](docs/analysis-plan.md), [prereg.toml](analysis/prereg.toml).

## Decisions

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-local-first-duckdb-parquet.md) | Local-first: DuckDB and Parquet replace a cloud warehouse |
| [0002](docs/adr/0002-opensky-terms-and-three-tiers.md) | OpenSky rows stay local: three tiers of reproducibility |
| [0003](docs/adr/0003-official-counts-as-traffic-truth.md) | Official counts are the traffic truth |
| [0004](docs/adr/0004-airport-selection-by-official-2019-movements.md) | Airports are selected by official 2019 movements |
| [0005](docs/adr/0005-weather-events-from-metar.md) | Weather events come from METAR observations |
| [0006](docs/adr/0006-question-and-estimator.md) | The question is reformulated and the estimator stays small |
| [0007](docs/adr/0007-static-site-from-committed-exports.md) | A static site built from committed exports |
| [0008](docs/adr/0008-approach-showpiece-threejs.md) | A 3D showpiece beside the finding page |

## Limits

- Every estimate compares groups of flights. Upper winds, weather at the origin and traffic mix are only partly controlled, so results are gaps and associations.
- Cancelled, diverted and ground-held flights are invisible in tracked time, so the gap leaves out part of what bad weather costs.
- Tracked time runs from the first to the last message received, and can include some taxi or de-icing time where receivers hear the airport surface.
- A low cloud base with good visibility counts as clear weather.
- Busy and quiet months hardly share the calendar: no month compares many busy airports with many quiet ones, so fleet, carriers and everything else that changed with the pandemic move with traffic.
- Intervals treat ISO weeks as independent. Weather that lasts longer than a week makes them too narrow: with calendar months as the cluster, the interval of the busy-month gap is 45% wider and that of the difference 35% wider.
- Airports in one country shared travel rules, so 20 airports hold fewer than 20 independent points.

## How this was built

I designed, directed and verified this project. Coding agents (Claude Code) wrote the code. My part was the question, the analysis plan frozen before the flight results, the acceptance criteria, and the controls that let me trust code I did not type: contracts and reconciliation tests in dbt, seven rules broken on purpose with every break caught, an independent recalculation of the published numbers in separate SQL, and a clean-clone run in CI. The commit history shows the pace this way of working allows.

## Sources and licences

| Source | Used for | Terms |
|---|---|---|
| [OpenSky Network flight list](https://doi.org/10.5281/zenodo.7923702) | Tracked time within routes, capture audit | Non-profit research and education, no redistribution: no rows in this repository |
| [EUROCONTROL Aviation Intelligence Portal](https://ansperformance.eu/data/) | Traffic levels, airport selection, ground delay | Non-commercial use with the source named |
| [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/request/download.phtml) | Weather reports per airport | Public domain |
| [OurAirports](https://ourairports.com/data/) | Airport names, codes and elevation | Public domain |

Citations:

- Xavier Olive, Martin Strohmeier and Jannis Lübbe (2023). Crowdsourced air traffic data from The OpenSky Network 2020, version v23.00. Zenodo. https://doi.org/10.5281/zenodo.7923702
- Matthias Schäfer, Martin Strohmeier, Vincent Lenders, Ivan Martinovic and Matthias Wilhelm. "Bringing Up OpenSky: A Large-scale ADS-B Sensor Network for Research". IPSN 2014.
- Martin Strohmeier, Xavier Olive, Jannis Lübbe, Matthias Schäfer and Vincent Lenders. "Crowdsourced air traffic data from the OpenSky Network 2019-2020". Earth System Science Data 13(2), 2021. https://doi.org/10.5194/essd-13-357-2021
- Xavier Olive. "traffic, a toolbox for processing and analysing air traffic data". Journal of Open Source Software 4(39), 2019.
- The OpenSky Network, https://www.opensky-network.org
- Source: EUROCONTROL Aviation Intelligence Portal, https://ansperformance.eu/data/. Ratios, bands, rankings and delay comparisons are own calculations based on EUROCONTROL data.
- Weather observations from the Iowa Environmental Mesonet of Iowa State University.
- Airport reference data from OurAirports.

Full terms are in [DATA_LICENSES.md](DATA_LICENSES.md). The code is under the [MIT licence](LICENSE); the data keeps the terms of each publisher.

## Read more

- [docs/METHODOLOGY.md](docs/METHODOLOGY.md): how the estimate is computed, and where each number comes from.
- [docs/DATA.md](docs/DATA.md): source facts the code depends on.
- [CONVENTIONS.md](CONVENTIONS.md): SQL and Python conventions.
