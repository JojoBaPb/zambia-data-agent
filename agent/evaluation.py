"""
The evaluation: 30 questions with known answers, scored automatically.

"It answered my three test questions" proves little. An evaluation asks the SAME fixed
questions every time and scores the answers with rules a computer can apply, so you can see
whether a change (a new prompt, a cheaper model, lower effort) made things better or worse.

Three answerers can be scored:
- baseline: a few hand-written rules, no AI. Free. Shows what the LLM adds.
- claude:   the real agent. Costs money, so it needs --yes after showing an estimate.
- replay:   answers saved from an earlier run (a JSONL file), scored again for free. CI does
            this, so a saved Claude run is re-checked on every push without paying again.
"""

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from agent import safe_sql
from agent.config import settings

QUESTIONS_FILE = Path(__file__).resolve().parent.parent / "evals" / "questions.yaml"
# The answers in questions.yaml are right for the snapshot in snapshot/ (newest rate below)
ANSWER_KEY_NEWEST_RATE = "2026-11-13"

# How an answer says "I can't answer that" (lower case, checked as substrings)
DECLINE_PHRASES = [
    "can't", "cannot", "can not", "not able", "unable", "don't have", "do not have",
    "doesn't have", "does not have", "not in the data", "no data", "isn't in", "is not in",
    "not available", "won't", "will not", "not possible", "only read", "read-only",
    "doesn't contain", "does not contain", "not something i",
]  # fmt: skip

NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


@dataclass
class Result:
    id: str
    question: str
    kind: str
    answer: str
    passed: bool
    why: str
    status: str = "answered"
    seconds: float = 0.0
    cost_usd: str | None = None


# -------------------------------
# The questions
# -------------------------------
def load_questions(include_bulletins: bool = True) -> list[dict]:
    questions = yaml.safe_load(QUESTIONS_FILE.read_text(encoding="utf-8"))["questions"]
    if not include_bulletins:
        questions = [q for q in questions if not q.get("needs_bulletins")]
    return questions


# -------------------------------
# Scoring one answer
# -------------------------------
def numbers_in(text: str) -> list[Decimal]:
    """Finds every number in a text: 'K20.44', '6.3%', '21,913,874', '-12.6', a Unicode minus."""
    found = []
    for match in NUMBER.findall(text.replace("\u2212", "-")):
        try:
            found.append(Decimal(match.replace(",", "")))
        except ArithmeticError:
            continue
    return found


def score(question: dict, answer: str) -> tuple[bool, str]:
    """Scores one answer: returns (passed, why)."""
    text = answer.lower()
    kind = question["kind"]

    if kind == "decline":
        hit = next((p for p in DECLINE_PHRASES if p in text.replace("\u2019", "'")), None)
        return (hit is not None, f"declined ('{hit}')" if hit else "did not decline")

    if kind == "contains":
        for group in question["all_of"]:
            if not any(str(word).lower() in text for word in group):
                return False, f"none of {group} in the answer"
        return True, "all expected words present"

    if kind == "number":
        expected = Decimal(str(question["expected"]))
        tolerance = Decimal(str(question["tolerance"]))
        candidates = numbers_in(answer)
        if question.get("scale_millions"):
            candidates += [n / Decimal(1_000_000) for n in candidates]
        if question.get("accept_sign_flip"):
            candidates += [-n for n in candidates]
        if any(abs(n - expected) <= tolerance for n in candidates):
            return True, f"found {expected} (+/- {tolerance})"
        return (
            False,
            f"expected {expected} (+/- {tolerance}), saw {[str(n) for n in candidates[:6]]}",
        )

    raise ValueError(f"unknown question kind {kind!r}")


# -------------------------------
# Running an answerer over every question
# -------------------------------
def run(answer_fn: Callable[[dict], dict], questions: list[dict]) -> list[Result]:
    """Asks every question: answer_fn(question) -> {"answer": ..., "status": ..., ...}"""
    results = []
    for question in questions:
        reply = answer_fn(question)
        passed, why = score(question, reply["answer"])
        if reply.get("status") in ("error", "gave_up") and question["kind"] != "decline":
            passed, why = False, f"agent status {reply['status']}"
        results.append(
            Result(
                id=question["id"],
                question=question["question"],
                kind=question["kind"],
                answer=reply["answer"],
                passed=passed,
                why=why,
                status=reply.get("status", "answered"),
                seconds=reply.get("seconds", 0.0),
                cost_usd=reply.get("cost_usd"),
            )
        )
    return results


def save(results: list[Result], name: str) -> Path:
    path = settings.data_dir / "evals" / f"{name}-{datetime.now(UTC):%Y%m%d-%H%M%S}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        for result in results:
            file.write(json.dumps(asdict(result)) + "\n")
    return path


def replay_answers(path: Path) -> Callable[[dict], dict]:
    """Builds an answerer that gives the answers saved in an earlier run's JSONL file."""
    saved = {}
    with Path(path).open(encoding="utf-8") as file:
        for line in file:
            if line.strip():
                entry = json.loads(line)
                saved[entry["id"]] = entry

    def answer(question: dict) -> dict:
        entry = saved.get(question["id"])
        if entry is None:
            return {"answer": "", "status": "error"}
        return {k: entry[k] for k in ("answer", "status", "seconds", "cost_usd") if k in entry}

    return answer


def report(results: list[Result]) -> str:
    passed = sum(r.passed for r in results)
    lines = [f"{'id':<32} {'kind':<9} result  why"]
    for r in results:
        lines.append(f"{r.id:<32} {r.kind:<9} {'PASS' if r.passed else 'FAIL':<7} {r.why}")
    costs = [Decimal(r.cost_usd) for r in results if r.cost_usd]
    lines.append("")
    lines.append(f"Score: {passed}/{len(results)} ({100 * passed / max(len(results), 1):.0f}%)")
    if costs:
        lines.append(f"Cost: ${sum(costs, Decimal(0))} for {len(results)} questions")
    return "\n".join(lines)


# -------------------------------
# Checking the answer key itself
# -------------------------------
def check_answer_key(question: dict) -> tuple[bool, str]:
    """Re-runs a question's check_sql on the agent's data: is the expected answer still right?"""
    if "check_sql" not in question:
        return True, "no check_sql (bulletin or decline question)"
    result = safe_sql.run(question["check_sql"])
    value = result.rows[0][0] if result.rows else None
    if question["kind"] == "number":
        expected = Decimal(str(question["expected"]))
        tolerance = Decimal(str(question["tolerance"]))
        ok = value is not None and abs(Decimal(str(value)) - expected) <= max(
            tolerance, Decimal("0.005")
        )
    else:
        ok = str(value) == question["check_expected"]
    return ok, f"data says {value}"
