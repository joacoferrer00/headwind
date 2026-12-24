# headwind

Extra minutes in the air for flights landing in bad weather at Europe's busiest airports, 2019 to 2022, rebuilt on one machine with DuckDB, dbt and a static site.

## The question

How many more minutes do flights spend in the air when they land in bad weather at one of Europe's 20 busiest airports, measured against the same route in clear weather that month? And is that gap smaller in months when the airport handled under half of its baseline traffic?

A second question, from the first version of the project, is kept with its statistical limits stated: did airports that absorbed weather better before 2020 get their traffic back faster?

The [analysis plan](docs/analysis-plan.md) fixes the definitions, decision rules and headline sentences. It was tagged `analysis-plan-v1` before results, and later changes are dated in [docs/deviations.md](docs/deviations.md).

<!-- FINDING BLOCK: start. Written from the exports of a full run. -->

## The finding

**Flights landing in bad weather at a busy European hub spent 2.8 more minutes in the air than the same route in clear weather that month (95% CI 2.4 to 3.3). On routes flown in both periods the gap was 2.8 minutes in busy months and 1.2 in months below half of baseline traffic (difference 1.5, 95% CI 0.9 to 2.1).** <!-- site/data/meta.json: headline -->

In 2022 the 20 airports stood at 62% to 92% of their pre-shock baseline by official counts. Raw crowdsourced counts would have put 7 of them above their 2019 level. <!-- site/data/meta.json: second_line -->

1. **The busy-month gap holds under every registered alternative.** 2.8 minutes (95% CI 2.4 to 3.3), and 2.2 to 3.2 across 4 of 4 alternative definitions; 45,980 bad-weather and 516,968 clear-weather arrivals over 108 weeks. A placebo with weather from a week later reads 0.00 (-0.27 to 0.27). Limit: the same estimator on departures reads 0.23 (0.03 to 0.42), so a little of the gap may come from upper winds or ground time.
   <!-- site/data/penalty.json: scope=pooled, band=high, role=arrival (estimate, ci_lo, ci_hi, n_treated, n_control, treated_weeks); scope=pooled, role=departure; scope=pooled, role=placebo. site/data/sensitivity.json: test=P, role=decision -->
2. **Quiet months show a smaller gap.** On routes flown in both periods it was 2.76 minutes in busy months and 1.23 in months below half of baseline traffic: a difference of 1.53 (95% CI 0.91 to 2.12), from 47,941 bad-weather arrivals. Limit: this is an association, since quiet months hold one winter and two springs and differ in fleet and carrier mix.
   <!-- site/data/penalty.json: scope=l_standardised, role=arrival, band=high/low/difference (estimate, ci_lo, ci_hi, n_treated) -->
3. **Delay on the ground moves with load too.** Flow-management delay attributed to the arrival airport was 3.5 minutes per arrival higher on adverse days than on benign days in busy months (95% CI 3.1 to 4.0; 1,065 adverse and 4,179 benign airport-days), against 0.2 (0.1 to 0.4) in quiet months. Limit: it counts all delay causes, by day, and is descriptive.
   <!-- site/data/ground.json: scope=pooled, band=high and low (estimate, ci_lo, ci_hi, n_adverse_days, n_benign_days) -->
4. **Airports differ widely.** Across the 20 airports the busy-month gap runs from 0.06 minutes at Stockholm Arlanda (95% CI -0.68 to 0.79) to 6.13 at Barcelona (4.93 to 7.33), with a ranking reliability of 0.85. Limit: origin weather and traffic mix are only partly controlled, and several intervals overlap.
   <!-- site/data/hubs.json: role=study, icao ESSA and LEBL (penalty_estimate, penalty_ci_lo, penalty_ci_hi); reliability -->
5. **The original question came out the other way round.** Airports with a larger weather gap before 2020 stood higher in 2022: r = -0.46 with the gap sign flipped (95% CI -0.75 to -0.02, 20 airports). Limit: the margin is thin, and the shrunk version of the same test is inconclusive (-0.44, -0.74 to 0.01).
   <!-- site/data/original_question.json: stats, variant=unshrunk and shrunk (r, ci95_lo, ci95_hi, n_airports) -->

![Extra minutes in the air by kind of bad weather, busy and quiet months](docs/img/finding.svg)

Filled marks are busy months, hollow marks quiet ones; the thick part of a line is its 95% interval; grey rows are descriptive and stay out of the pooled estimate. The chart uses all routes of each period, so its pooled quiet-month value is 1.4, while insight 2 keeps only routes flown in both periods.
<!-- site/data/penalty.json: scope=pooled, band=low, role=arrival (estimate) -->

**Rows processed.** 117,258,215 source flight rows, 14,368,502 flights touching the airports in scope, 4,631,433 study arrivals. Every build runs dbt tests that reconcile those layers.
<!-- site/data/meta.json: counts.source_rows, counts.scoped_flights, counts.arrivals_analysed -->

**Rules broken on purpose.** 7 rules were broken one at a time on the demo tier, and the named test caught 7 of 7.
<!-- site/receipts/mutations.json: rows, rows with caught=true -->

<!-- FINDING BLOCK: end -->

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

Requires [uv](https://docs.astral.sh/uv/). Python and every dependency come from the lock file.

```bash
uv sync --frozen

# Synthetic data, no download, under 5 minutes
uv run headwind demo

# Real data
uv run headwind full
```

`uv run headwind full` downloads the 48 monthly flight files from Zenodo when they are absent and checks each against its published checksum. They come under the OpenSky terms: non-profit research and education, no redistribution. Read [DATA_LICENSES.md](DATA_LICENSES.md) before running it.

`uv run headwind official --check` rebuilds the official tier alone, and `uv run headwind check` runs the local quality gate.

## Engineering highlights

- **Typed ingest with checksums and a manifest.** Every file is matched to a lock entry, and readers never infer a type: [schemas.py](src/headwind/schemas.py), [ingest/](src/headwind/ingest/), [sources.lock.json](data/sources.lock.json).
- **Contracts on the marts.** Column names and types are enforced by dbt: [models/marts/](headwind_dbt/models/marts/).
- **Tests that reconcile layers.** Row counts are followed from the manifest to the arrival funnel: [headwind_dbt/tests/](headwind_dbt/tests/).
- **An independent check of the estimator.** The numpy result equals a plain SQL computation: [test_estimator.py](tests/unit/test_estimator.py).
- **Mutation receipt.** Rules are broken on purpose and the test that must fail is named: [mutate.py](src/headwind/checks/mutate.py), [mutations.json](site/receipts/mutations.json).
- **UTC pinned.** One connection helper and the dbt profile set the session zone, with a test on both: [config.py](src/headwind/config.py), [test_utc.py](tests/guards/test_utc.py).
- **Plan tagged before results.** `analysis-plan-v1` holds the rules, and a lock file fails the gate on any silent edit: [analysis-plan.md](docs/analysis-plan.md), [prereg.toml](analysis/prereg.toml).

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
- The quiet months hold one winter and two springs.
- Airports in one country shared travel rules, so 20 airports hold fewer than 20 independent points.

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
