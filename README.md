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

## 🧪 Run the Tests

```bash
pytest
```

## 🛠 Tech Stack

| Component | Technology |
|---|---|
| Language | Python 3.14 |
| Data | DuckDB (a read-only copy of the pipeline's marts) |
| Settings | pydantic-settings |
| CI | GitHub Actions |
