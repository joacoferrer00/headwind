{% docs __overview__ %}

# Headwind

Extra time in the air for flights that land in bad weather at the busiest airports of the EU,
EFTA and the UK, 2019 to 2022, and how that gap moves with traffic load.

## Sources

| Source | What it gives | Where it is read |
|---|---|---|
| EUROCONTROL airport traffic | Official IFR movements per airport and day, 2018 to 2022 | `stg_eurocontrol__airport_traffic` |
| EUROCONTROL arrival ATFM delay | Delay minutes per airport and day, by cause, 2019 to 2022 | `stg_eurocontrol__airport_delay` |
| METAR reports (IEM archive) | Visibility, wind and present weather at each airport | `stg_iem__metar` |
| OurAirports | Airport elevation, position and codes | `stg_ourairports__airports` |
| OpenSky flight list | First and last contact of each tracked flight | `stg_opensky__flights` |

`headwind ingest` verifies every file against `data/sources.lock.json` and writes typed Parquet.
The models read those files through the `bronze` source.

## Tiers

The same project builds three databases, chosen by the dbt target.

| Target | Data | Flight models |
|---|---|---|
| `demo` | A seeded synthetic world with planted answers | built |
| `official` | The committed EUROCONTROL, METAR and OurAirports files | left out (`--exclude tag:flights`) |
| `full` | The committed files plus the OpenSky flight list, which stays local | built |

## Layers

- **Staging** (`stg_`): one view per source, renamed and typed. Present-weather tokens are parsed
  here.
- **Intermediate** (`int_`): the airport selection rule, the weather class of every airport-hour and
  airport-day, and the flight list reduced to the selected airports, deduplicated and flagged.
- **Marts** (`dim_`, `mart_`, `audit_`): the tables that the analysis and the page read. Every
  one enforces a contract.

## Rules that every model follows

- Every session runs in UTC. Days, hours, 6-hour blocks, months and ISO weeks are UTC.
- Traffic levels come from official counts. Counts of flight rows mix traffic with receiver
  coverage and are reported as capture only.
- An hour without a METAR report is unknown and never counts as benign.
- A ratio with a zero or missing denominator is NULL, and nothing is rounded in a table.
- Registered thresholds live in the `vars` of `dbt_project.yml` and mirror `analysis/prereg.toml`.
- Aircraft identifiers stop at `int_flights_scoped`.

Definitions and decision rules: `docs/analysis-plan.md`. Source facts: `docs/DATA.md`.

{% enddocs %}
