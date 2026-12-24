# Conventions

Ruff, mypy, sqlfluff and the text lint enforce the mechanical part. `uv run headwind check` runs all of them.

## SQL and dbt

- DuckDB dialect. `.sqlfluff` is the source of truth on style: lowercase keywords, functions, types and identifiers, lines up to 100 characters.
- 4-space indentation, trailing commas, one column per line.
- CTEs over subqueries, read top to bottom. One model per file.
- `ref()` and `source()` only. No file path or database name in a model, except where a source declares it.
- `select *` only when reading straight from a source or a ref in an import CTE.
- Layers and names: `stg_<source>__<entity>`, `int_<entity>_<what>`, `dim_<entity>`, `mart_<concept>`.
- Columns are `snake_case`. Timestamps end in `_at` and are UTC, dates end in `_date`, booleans read as a statement (`is_`, `has_`, `in_`, `passes_`), and units are part of the name where ambiguous (`delay_minutes`).
- One `.yml` beside each model: description and tests on the grain. Marts enforce a contract.
- Nothing is rounded in a table. A ratio with a zero or missing denominator is NULL.

## Python

- Python 3.11, ruff format, line length 88, `mypy --strict` on `src/`.
- Open DuckDB only through `headwind.config.connect()`, which pins the session to UTC.
- Paths come from `headwind.config.paths(tier)`. No absolute path in code or output.
- Column types of every source live in `headwind/schemas.py`, and readers never infer them.
- Downloads are checked against `data/sources.lock.json`, and a partial file is never accepted.
- Comments explain why. Docstrings are short.

## Tests

- `tests/unit/`: one behaviour per test, no network.
- `tests/planted/`: the demo tier recovers the answers planted in the synthetic data.
- `tests/guards/`: properties of the repository and of its published files. A guard on committed results fails when a file is absent. A guard on the demo or official tier skips while that tier is not built.

## Text

- English. No em-dashes or en-dashes.
- State what is, without setting it against what it is not.
- No number typed into the page: every figure there comes from an export or the plan. A number typed into a document names its export, and `tests/guards/test_readme_headline.py` checks the headline sentences and the main figures of the README.

## Data

- No OpenSky row in a tracked file, fixture, log or report, and no aircraft identifier in an export.
- `uv run headwind full` is the only way to publish results: it writes `site/data/` and, at the end, `site/receipts/run.json` with the code hash of the same run and the checksum of every result file. An `export` on its own leaves that receipt behind, and the gate fails. Run it from a clean tree.
- The analysis plan and `analysis/prereg.toml` are frozen. A change is a new `analysis/prereg.lock` and a dated entry in `docs/deviations.md` that quotes the first 12 characters of the new checksum. An entry for a change to either frozen file is committed and pushed before the run it refers to. An entry written after a run says so.
