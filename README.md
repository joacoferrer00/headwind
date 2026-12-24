# headwind

How many more minutes do flights spend in the air when they land in bad weather at one of Europe's 20 busiest airports, measured against the same route in clear weather that month? And is that gap smaller in months when the airport handled under half of its baseline traffic?

The first version of this project asked a second question, kept here with its statistical limits stated: did airports that absorbed weather better before 2020 get their traffic back faster?

The [analysis plan](docs/analysis-plan.md) fixes the definitions, decision rules and headline sentences. It was tagged `analysis-plan-v1` before results, and later changes are dated in [docs/deviations.md](docs/deviations.md).

<!-- FINDING BLOCK: start. Written from the exports of a full run. -->

> **Results are not published here yet.** This block will hold the headline and second line of the full run, the main chart and the lines that say which run produced them.

<!-- FINDING BLOCK: end -->

## Three tiers

The flight files may not be redistributed, so each tier states what it can rebuild and from what.

| Tier | Data | What it shows | Where it runs |
|---|---|---|---|
| demo | Synthetic world from a seed, with known answers planted in it | The pipeline end to end, and that the estimates recover the planted truths | Any clone, and CI |
| official | The committed EUROCONTROL, METAR and OurAirports files, no flights | Airport selection, traffic recovery, weather validation and ground delay, compared with the committed results | Any clone, and CI |
| full | The official files plus the OpenSky flight files, downloaded by each user | Every published number | A local machine |

## Run it

Requires [uv](https://docs.astral.sh/uv/). Python and every dependency come from the lock file.

```bash
uv sync --frozen

# Synthetic data, no download
uv run headwind demo

# Real data: downloads the flight files from Zenodo when they are absent
uv run headwind full
```

`uv run headwind official --check` rebuilds the official tier alone, and `uv run headwind check` runs the local quality gate.

## Architecture

```mermaid
flowchart LR
    subgraph sources [Sources]
        flights[OpenSky flight list]
        traffic[EUROCONTROL traffic and ATFM delay]
        metar[METAR observations]
        airports[OurAirports]
    end
    flights --> ingest[Ingest: checksums, typed reads]
    traffic --> ingest
    metar --> ingest
    airports --> ingest
    synth[Synthetic generator] -.demo tier.-> ingest
    ingest --> bronze[(Parquet)]
    bronze --> dbt[dbt on DuckDB: staging, intermediate, marts]
    dbt --> analysis[Estimates and verdicts in numpy]
    analysis --> export[Result files in JSON]
    export --> site[Static site]
```

Everything runs on one machine: no warehouse, no hosted service, no account.

## Sources and licences

| Source | Used for | Terms |
|---|---|---|
| [OpenSky Network flight list](https://doi.org/10.5281/zenodo.7923702) | Tracked time within routes, capture audit | Non-profit research and education, no redistribution: no rows in this repository |
| [EUROCONTROL Aviation Intelligence Portal](https://ansperformance.eu/data/) | Traffic levels, airport selection, ground delay | Non-commercial use with the source named |
| [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/request/download.phtml) | Weather reports per airport | Public domain |
| [OurAirports](https://ourairports.com/data/) | Airport names, codes and elevation | Public domain |

Full terms and citations are in [DATA_LICENSES.md](DATA_LICENSES.md). The code is under the [MIT licence](LICENSE); the data keeps the terms of each publisher.

## Read more

- [docs/METHODOLOGY.md](docs/METHODOLOGY.md): how the estimate is computed.
- [docs/DATA.md](docs/DATA.md): source facts the code depends on.
- [docs/adr/](docs/adr/): one record per design decision.
- [CONVENTIONS.md](CONVENTIONS.md): SQL and Python conventions.
