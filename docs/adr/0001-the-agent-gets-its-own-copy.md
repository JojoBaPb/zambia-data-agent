# 0001: The agent gets its own copy of the tested data

## Context
The agent runs SQL that a language model writes. The pipeline's warehouse also holds raw
tables, the run log, and whatever is added later, and DuckDB lets only one process hold a
file that is being written.

## Decision
`python -m agent sync` copies only the dbt marts and reference tables into `data/agent.duckdb`
(from the pipeline's warehouse, opened read-only, or from the Parquet snapshot in `snapshot/`).
The new file is built under a temporary name and renamed at the end.

## Consequences
- Least privilege by construction: tables that aren't copied can't be queried, whatever SQL
  the model writes.
- The pipeline can write while the agent answers; answers only change after a sync.
- The agent's data can be a little behind the pipeline. Sync after each pipeline run.
