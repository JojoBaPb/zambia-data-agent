<h1 align="center">🤖 Zambia Data Agent</h1>

<p align="center">
Ask questions about Zambian economic data in plain English and get answers backed by the
numbers, with guardrails, citations and an evaluation set.
</p>

---

> 🚧 Work in progress: this README grows with every stage of the build.

The data comes from [Zambia Data Pipeline](https://github.com/JojoBaPb/zambia-data-pipeline):
Bank of Zambia exchange rates, ZamStats inflation and World Bank indicators, tested by dbt.

## ⚙️ Manual Installation

```bash
python -m venv venv
# Windows:            venv\Scripts\activate
# Linux/macOS/Termux: source venv/bin/activate
pip install -r requirements-dev.txt
python -m agent sync --from-snapshot   # or: python -m agent sync (from the pipeline's warehouse)
python -m agent tables
```

## 🗄 What the Agent Can See

Only the pipeline's **tested** tables (the dbt marts and three reference lists), copied into
the agent's own read-only database by `python -m agent sync`. Raw tables and the run log are
never copied, so no question can reach them. A Parquet snapshot from 13 November 2026 is kept
in `snapshot/` (about 220 KB) so the agent and its tests work without the pipeline.

## 📖 The Data Guide

A model can only write good SQL for tables it understands. `agent/data_guide.yaml` explains
every table and column in plain words (units, what "up" means, how months are stored, the 2013
kwacha rebasing, which month is still running), and the agent adds what the data covers right
now, read from the database. Tests fail if a column exists without a description, or the
other way round, so the guide can't drift from the data.

## 🛡 SQL Guardrails

The model writes SQL; `agent/safe_sql.py` decides whether it runs. Measured before writing it:
a plain **read-only** DuckDB connection still let SQL read `C:/Windows/win.ini`, attach the
pipeline's warehouse, install extensions and write a file with `COPY ... TO`. So there are
four layers, each enough on its own for some attacks:

1. **A locked-down connection:** read-only, `enable_external_access = false` (no files,
   network, `ATTACH` or `COPY TO`), then `lock_configuration = true` so SQL can't undo it.
2. **A parser check before anything runs** (sqlglot): exactly one `SELECT`, every table on the
   allow-list, no table functions such as `read_csv(...)`. The refusal says why, so the model
   can fix its query.
3. **At most 200 rows** come back.
4. **A 10-second timeout** interrupts runaway queries.

```bash
python -m agent sql "SELECT max(rate_date) FROM fct_kwacha_daily"
python -m agent sql "SELECT * FROM read_csv('C:/Windows/win.ini')"   # REFUSED
```

## 🧪 Run the Tests

```bash
pytest
```

## 🛠 Tech Stack

| Component | Technology |
|---|---|
| Language | Python 3.14 |
| Data | DuckDB (a read-only copy of the pipeline's marts) |
| SQL checks | sqlglot |
| Data guide | YAML (pyyaml) |
| Settings | pydantic-settings |
| CI | GitHub Actions |
