<h1 align="center">Zambia Data Agent</h1>

<p align="center">
Ask questions about Zambia's economy in plain English. Claude answers from tested data, behind
SQL guardrails, cites ZamStats for the "why", and is scored on a 30-question evaluation.
</p>

<p align="center">
<a href="https://github.com/JojoBaPb/zambia-data-agent/actions/workflows/ci.yml"><img src="https://github.com/JojoBaPb/zambia-data-agent/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</p>

---

The data comes from my [Zambia Data Pipeline](https://github.com/JojoBaPb/zambia-data-pipeline):
Bank of Zambia exchange rates since 2006, ZamStats inflation by group, and World Bank indicators
for Zambia and its eight neighbours, all tested by dbt. This project puts a language model on
top of it, and spends most of its effort on the parts that make that safe and checkable.

## What This Demonstrates

- **Guardrails tested against real attacks** – a read-only DuckDB connection still let SQL read
  system files, attach other databases and write files. Four layers stop all of it, each tested alone.
- **Least privilege by construction** – the agent gets its own copy of only the tested tables.
- **An agent loop written out by hand** – every `stop_reason` handled, refusals fed back so
  Claude fixes its own SQL, a step limit, and the request checked through the real SDK.
- **Retrieval with citations** – BM25 over 10,779 passages from 59 ZamStats bulletins.
- **An evaluation, not a demo** – 30 questions whose answers are checked against the data,
  a no-AI baseline (12/30) to beat, and free re-scoring of saved runs in CI.
- **Traces and cost** – every question's model calls, tool calls, seconds and dollars.

## How It Works

```mermaid
flowchart LR
    Q[Question] --> C[Claude Opus 5.5]
    C -- run_sql --> G[Guardrails: parse, allow-list, rows, timeout] --> D[(agent.duckdb<br/>tested marts only)]
    C -- search_bulletins --> B[(BM25 index<br/>ZamStats bulletins)]
    D --> C
    B --> C
    C --> A[Answer with numbers, dates and citations]
    C -.-> T[Trace: tokens, seconds, cost]
```

## Real Numbers

Measured on 13 November 2026.

| What | Number |
|---|---|
| Tables the agent can see / rows | 8 / about 25,600 (snapshot: about 220 KB of Parquet) |
| SQL attacks that worked on a plain read-only connection / with the guardrails | 5 of 7 / 0 of 7 |
| Bulletins indexed for search / passages / time to index | 59 / 10,779 / 13 minutes |
| Evaluation: baseline (no AI) | 12 / 30 |
| Evaluation: Claude Opus 5.5 | **not run yet** (needs an API key; see below) |
| Automated tests (none call Claude, none use the internet) | 146 |

## Getting Started

```bash
python -m venv venv
# Windows:            venv\Scripts\activate
# Linux/macOS/Termux: source venv/bin/activate
pip install -r requirements-dev.txt

python -m agent sync --from-snapshot     # or: python -m agent sync  (the pipeline's warehouse)
python -m agent index-bulletins          # optional: the pipeline's bulletin PDFs, for "why"
python -m agent sql "SELECT max(rate_date) FROM fct_kwacha_daily"
python -m agent eval                     # the free baseline
```

To ask Claude, create an API key at https://platform.claude.com and set it for this terminal:

```bash
# PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."    bash: export ANTHROPIC_API_KEY=sk-ant-...
python -m agent ask "Why did inflation change in October 2026?" --show-sql
python -m agent eval --answerer claude          # shows the estimated cost first
python -m agent eval --answerer claude --yes    # about $2 for 30 questions (an estimate)
python -m agent traces
```

Docker: `docker build -t zambia-agent .` then
`docker run --rm -e ANTHROPIC_API_KEY zambia-agent ask "..."`.

## SQL Guardrails

1. **A locked-down connection:** read-only, `enable_external_access = false` (no files,
   network, `ATTACH`, `COPY TO` or extensions), then `lock_configuration = true`.
2. **A parser check before anything runs** (sqlglot): exactly one `SELECT`, every table on the
   allow-list, no table functions. Refusals say why, so Claude can fix its query.
3. **At most 200 rows** come back. 4. **A 10-second timeout** interrupts runaway queries.

## The Agent

Claude (`claude-opus-5-5`, effort `medium`) gets instructions, a data guide (every table and
column explained, with what the data covers right now) and two tools: `run_sql` and
`search_bulletins`. The loop in `agent/assistant.py` follows the Claude API docs: thinking stays
on and `effort` sets its depth; `tool_choice` stays `auto` with `strict` tool schemas (forcing a
tool is an error on this model); the system prompt is cached; `refusal`, `max_tokens` and API
errors are handled; server-side fallback retries a declined request on another model; at most
8 requests per question.

## The Evaluation

30 questions in `evals/questions.yaml`: exchange rates (including the 2013 rebasing),
inflation, both together, the neighbours, three "why" questions and three the agent must
decline. Scored by rules (a number within a tolerance, required words, or a clear decline).
CI runs the baseline (minimum 12) and re-scores every saved Claude run in `evals/results/` for
free. See [docs/failure-cases.md](docs/failure-cases.md) for where things go wrong.

## Traces

One JSON line per question in `data/traces/<date>.jsonl`: each model call (seconds, tokens,
stop reason), each tool call, and the cost. `python -m agent traces` gives median and p95
seconds, tool calls per question, and total cost.

## Decisions and Trade-offs

- **Its own copy of the data** instead of the pipeline's warehouse: least privilege and no lock
  fights, at the price of syncing ([adr/0001](docs/adr/0001-the-agent-gets-its-own-copy.md)).
- **Four guardrail layers**, because "read-only" turned out not to mean safe
  ([adr/0002](docs/adr/0002-four-layers-of-sql-guardrails.md)).
- **A hand-written loop** instead of a framework: more code, every step visible
  ([adr/0003](docs/adr/0003-a-hand-written-agent-loop.md)).
- **BM25, not embeddings:** no extra service, but it matches words, not meanings
  ([adr/0004](docs/adr/0004-bm25-not-embeddings.md)).
- **Rule-based scoring with a baseline:** cheap and repeatable, but generous, so answers still
  get read by a person ([adr/0005](docs/adr/0005-an-evaluation-with-a-baseline.md)).

## Tech Stack

| Component | Technology |
|---|---|
| Model | Claude Opus 5.5 via the Anthropic Python SDK |
| Data | DuckDB (a read-only copy of the pipeline's marts) |
| SQL checks | sqlglot |
| Bulletin search | pdfplumber + BM25 (plain Python) |
| Data guide | YAML (pyyaml) |
| CI | GitHub Actions (lint, tests, evaluation) |

## How I Built This

I built this repository across 8 staged commits with an AI pair-programmer: for each stage I read through the change, reviewed the diff, ran `ruff` and `pytest`, and committed it myself before moving on. A few things I verified directly on Ubuntu 26.04 / Python 3.14.11:

- Caught a missing dependency in a clean venv: DuckDB 2.0.0 raised `ModuleNotFoundError: No module named 'pytz'` when reading UTC timestamps from `meta.sync` in `describe_sync()`, so I pinned `pytz==2026.6` in `requirements.txt` (`d21c420`).
- Reproduced the plain `read_only=True` DuckDB leak directly on Linux by reading `/etc/passwd` via `read_csv`, confirming why `enable_external_access = False` and `lock_configuration = true` are needed in `agent/safe_sql.py`.
- Built and smoke-tested the `Dockerfile` (`python:3.14-slim`) using a temporary wheelhouse mounted from my WSL pip cache (`20.0s` build; `docker run --rm zambia-agent tables` returned all 8 snapshot tables with newest rate `2026-11-13`). The uncached container PyPI download stalled around `19.8 kB/s` on `duckdb-2.0.0` and was canceled before finishing, so uncached build time was not measured.

The automated suite (`146` tests), SQL guardrails, bulletin search, tracing, and `12/30` keyword baseline are all verified locally. The paid Claude Opus 5.5 evaluation has not been run yet—I will add the real score, cost, latency, and failure notes once I run it against the `2026-11-13` snapshot.
