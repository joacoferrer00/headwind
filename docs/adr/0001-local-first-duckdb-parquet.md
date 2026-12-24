# 0001. Local-first: DuckDB and Parquet replace BigQuery and GCS

## Context

The first version ran on BigQuery and Cloud Storage. Billing on that project was disabled on 2026-09-02, so no model, test or CI job can run, and the published site could only be rebuilt from live warehouse queries. The input is 48 monthly files, 8.15 GB compressed, about 117 million rows. The build machine is a laptop with 16 GB of RAM, about 5 GB of it free. The rebuild has a hard limit of zero cloud spend and no new accounts.

## Options

1. Re-enable billing. Excluded by the spend limit.
2. BigQuery sandbox. It needs a GCP project, its tables expire after 60 days, and 23 GB of raw CSV exceeds the 10 GB storage allowance. A published site would again depend on a service staying alive.
3. MotherDuck free tier. It needs a new account and a token in CI. Hosting OpenSky rows on a shareable service also sits badly with clause 3(iii) of the data terms.
4. One dbt project with two targets (DuckDB and BigQuery). Two SQL dialects, one of which CI can never run.
5. Parquet files on disk, DuckDB as the only engine, dbt-duckdb for modelling.

## Decision

Option 5. Raw files are converted once to typed Parquet, one file per month. dbt runs on DuckDB with a 3 GB memory limit, a temp directory for spilling and one model at a time on the full target. Every statement filters to the study airports before it sorts or deduplicates, so no window runs over 117 million rows. Every DuckDB session is pinned to UTC through one connection helper and the dbt profile, because flight timestamps carry a zone and day, hour and week buckets would otherwise follow the clock setting of the machine; a test fails the build under any other zone. The last warehouse commit stays reachable as tag `v1-bigquery`.

## Cost

- No shared SQL endpoint. A reader who wants to query real flights has to download 8.15 GB.
- CI never sees real flights. ADR 0002 and ADR 0007 describe how that gap is covered.
- The project no longer shows warehouse features such as partitioning, clustering, byte caps and keyless CI authentication.
- Scale now depends on query discipline on one node. `headwind full` measures rows per layer and minutes per stage and writes them to `site/receipts/run.json`, and no scale claim goes beyond them.
- dbt docs are generated from the synthetic demo database, so their catalog statistics describe synthetic data.
