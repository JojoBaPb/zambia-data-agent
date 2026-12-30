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

## 💬 Asking Questions

```bash
# PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."    bash: export ANTHROPIC_API_KEY=sk-ant-...
python -m agent ask "How many kwacha did a US dollar cost on the newest day?" --show-sql
```

Claude (`claude-opus-5-5`, effort `medium`) gets the data guide and one tool, `run_sql`. It
writes a query, the guardrails decide whether it runs, the result (or the reason it was
refused) goes back to Claude, and it repeats until it can answer, at most 8 requests per
question. The loop is written by hand in `agent/assistant.py` so every step is visible.

Following the Claude API docs: thinking stays on and `effort` sets how hard Claude thinks;
`tool_choice` stays `auto` (forcing a tool is an error on this model) with `strict` tool
schemas; the system prompt is cached because it's identical for every question; and every
`stop_reason` is handled (`refusal`, `max_tokens`, `tool_use`). If Claude declines a request,
the API's server-side fallback retries it on a model it picks for that case.

Tests use a scripted fake Claude for the loop, and the **real Anthropic SDK over a fake
network** to prove the SDK accepts the exact request. No test spends money.

## 🧾 Traces, Speed and Cost

An agent is a loop that spends money, so every question is written down: one JSON line per
question in `data/traces/<date>.jsonl` with the answer, every model call (seconds, tokens,
why it stopped), every tool call (the SQL, whether it was refused, seconds) and the cost in
dollars from the token counts. `python -m agent traces` sums it up:

```text
questions            30
statuses             {'answered': ..., 'gave_up': ..., 'refused': ...}
median_seconds       ...
p95_seconds          ...         <- 95 of 100 questions were faster than this
average_tool_calls   ...
total_cost_usd       ...
```

Prices per million tokens come from the Claude API docs (Opus 5.5: $4 in, $20 out, $0.20 for
cached reads; cache writes cost 1.25x input). They change, so check them before quoting a cost.

## 🔎 Searching the Bulletins

The tables say inflation was 6.3% in October 2026; only ZamStats' bulletin says **why**. So the
agent has a second tool, `search_bulletins`, over the text of the monthly bulletins the
pipeline downloaded:

```bash
python -m agent index-bulletins                       # reads the pipeline's PDFs (a one-off, slow)
python -m agent search "inflation October 2026 fuel"  # what Claude's tool sees
```

Pages are cut into paragraph-sized passages and ranked with **BM25** (the classic search-engine
formula: rare words that appear often in a passage count most), in plain Python. Every result
carries its citation, e.g. `[ZamStats, The Monthly, October 2026, page 3]`, and Claude is told
to quote only what the passages say and cite them. The bulletins stay on your computer; nothing
from them is stored in this repository (the tests write their own small PDFs).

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
| Model | Claude Opus 5.5 via the Anthropic Python SDK |
| SQL checks | sqlglot |
| Bulletin search | pdfplumber + BM25 (plain Python) |
| Data guide | YAML (pyyaml) |
| Settings | pydantic-settings |
| CI | GitHub Actions |
