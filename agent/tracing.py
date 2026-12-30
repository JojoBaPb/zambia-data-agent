"""
Tracing: a written record of every question, what it cost, and how long each part took.

Every answer is appended as one line of JSON to data/traces/<date>.jsonl:

    {"question": ..., "status": "answered", "seconds": 7.4, "cost_usd": "0.0412",
     "model_calls": [{"seconds": 3.1, "input_tokens": 950, ..., "stop_reason": "tool_use"}],
     "steps": [{"tool": "run_sql", "input": {...}, "ok": true, "seconds": 0.02}], ...}

Why bother? An agent is a loop that spends money. Without a record you can't answer "why was
that answer wrong?", "which questions are slow?" or "what does a question cost?". Plain files
(one line per question) are enough: grep, pandas or DuckDB can all read them.
"""

import json
import statistics
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from agent.config import settings

# US dollars per million tokens, from the Claude API docs (November 2026). Prices change:
# check https://platform.claude.com/docs before trusting a cost figure.
# Writing to the prompt cache costs 1.25x the input price; reading from it is much cheaper.
PRICES = {
    "claude-opus-5-5": {"input": "4.00", "output": "20.00", "cache_read": "0.20"},
    "claude-sonnet-5-5": {"input": "2.00", "output": "10.00", "cache_read": "0.10"},
}
CACHE_WRITE_MULTIPLIER = Decimal("1.25")
MILLION = Decimal(1_000_000)


def cost_usd(
    model: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int
) -> Decimal | None:
    """Works out what these tokens cost in dollars (None for a model with no price)."""
    price = PRICES.get(model)
    if price is None:
        return None
    total = (
        input_tokens * Decimal(price["input"])
        + output_tokens * Decimal(price["output"])
        + cache_read * Decimal(price["cache_read"])
        + cache_write * Decimal(price["input"]) * CACHE_WRITE_MULTIPLIER
    ) / MILLION
    return total.quantize(Decimal("0.000001"))


def answer_cost(answer) -> Decimal | None:
    return cost_usd(
        settings.model,
        answer.input_tokens,
        answer.output_tokens,
        answer.cache_read_tokens,
        answer.cache_write_tokens,
    )


# -------------------------------
# Writing traces
# -------------------------------
def trace_file(day: datetime | None = None) -> Path:
    day = day or datetime.now(UTC)
    return settings.data_dir / "traces" / f"{day:%Y-%m-%d}.jsonl"


def record(answer) -> Path:
    """Appends one answer to today's trace file and returns the file."""
    cost = answer_cost(answer)
    entry = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": settings.model,
        "effort": settings.effort,
        **asdict(answer),
        "cost_usd": str(cost) if cost is not None else None,
    }
    path = trace_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry, default=str) + "\n")
    return path


# -------------------------------
# Reading them back
# -------------------------------
def read(folder: Path | None = None) -> list[dict]:
    folder = folder or settings.data_dir / "traces"
    entries = []
    for path in sorted(folder.glob("*.jsonl")):
        with path.open(encoding="utf-8") as file:
            entries += [json.loads(line) for line in file if line.strip()]
    return entries


def summary(entries: list[dict]) -> dict:
    """Sums up the numbers worth watching: how many, how they ended, how slow, how expensive."""
    if not entries:
        return {"questions": 0}
    seconds = sorted(e["seconds"] for e in entries)
    costs = [Decimal(e["cost_usd"]) for e in entries if e.get("cost_usd") is not None]
    statuses: dict[str, int] = {}
    for entry in entries:
        statuses[entry["status"]] = statuses.get(entry["status"], 0) + 1
    return {
        "questions": len(entries),
        "statuses": statuses,
        "median_seconds": round(statistics.median(seconds), 2),
        # p95 = 95 out of 100 questions were faster than this (the slow tail users notice)
        "p95_seconds": round(seconds[min(len(seconds) - 1, int(0.95 * len(seconds)))], 2),
        "average_tool_calls": round(sum(len(e["steps"]) for e in entries) / len(entries), 1),
        "total_cost_usd": str(sum(costs, Decimal(0))),
        "average_cost_usd": str((sum(costs, Decimal(0)) / len(costs)).quantize(Decimal("0.0001")))
        if costs
        else None,
    }
