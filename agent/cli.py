"""
Command line for the agent.

    python -m agent sync                    # copy the tested tables from the pipeline's warehouse
    python -m agent sync --from-snapshot    # ...or from the snapshot in this repository
    python -m agent tables                  # what the agent can see
    python -m agent sql "SELECT ..."        # run SQL through the same guardrails the model gets
    python -m agent ask "How many kwacha for a dollar today?"   # needs ANTHROPIC_API_KEY
    python -m agent index-bulletins        # read the pipeline's bulletin PDFs for searching
    python -m agent search "fuel prices October 2026"   # search them by hand
    python -m agent traces                  # questions so far: speed, tool calls, cost
    python -m agent eval                    # score the free baseline on the 30 questions
    python -m agent eval --answerer claude --yes   # score Claude (costs money)
    python -m agent eval --replay data/evals/claude-....jsonl   # re-score a saved run, free
"""

import argparse
import logging
import sys

from agent import assistant, baseline, bulletins, database, evaluation, safe_sql, tracing
from agent.logs import setup_logging

log = logging.getLogger("agent.cli")


# -------------------------------
# Commands
# -------------------------------
def cmd_sync(args: argparse.Namespace) -> int:
    """Builds (or rebuilds) the agent's own copy of the data."""
    try:
        counts = (
            database.sync_from_snapshot()
            if args.from_snapshot
            else database.sync_from_warehouse(args.warehouse)
        )
    except FileNotFoundError as error:
        print(f"{error}\nTip: python -m agent sync --from-snapshot", file=sys.stderr)
        return 1
    for table, rows in counts.items():
        print(f"{table:<35} {rows:>7} rows")
    return 0


def cmd_tables(args: argparse.Namespace) -> int:
    """Lists the tables the agent can see, and how fresh they are."""
    synced_from, synced_at, newest_rate = database.describe_sync()
    print(f"Synced from {synced_from} at {synced_at:%Y-%m-%d %H:%M}; newest rate {newest_rate}")
    with database.connect() as con:
        for table in database.TABLES:
            rows = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            print(f"  {table:<35} {rows:>7} rows")
    return 0


def cmd_sql(args: argparse.Namespace) -> int:
    """Runs one query through the guardrails and prints the result (or why it was refused)."""
    try:
        print(safe_sql.run(args.query).as_text())
    except safe_sql.UnsafeQuery as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    except safe_sql.QueryFailed as error:
        print(f"FAILED: {error}", file=sys.stderr)
        return 1
    return 0


def cmd_ask(args: argparse.Namespace) -> int:
    """Asks Claude one question and prints the answer, the SQL it ran and what it cost."""
    answer = assistant.ask(args.question)
    print(answer.text)
    if args.show_sql:
        for step in answer.steps:
            print(f"\n-- {'ok' if step.ok else 'REFUSED/FAILED'} ({step.seconds:.2f} s)")
            print(step.input.get("query", step.input))
    cost = tracing.answer_cost(answer)
    print(
        f"\n[{answer.status}, {answer.model_calls} model call(s), "
        f"{len(answer.steps)} tool call(s), {answer.seconds:.1f} s, "
        f"${cost if cost is not None else '?'}]",
        file=sys.stderr,
    )
    return 0 if answer.status == "answered" else 1


def cmd_index_bulletins(args: argparse.Namespace) -> int:
    """Reads every bulletin PDF into the search index."""
    try:
        counts = bulletins.index_bulletins(args.folder)
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 1
    print(
        f"{counts['bulletins']} bulletins, {counts['chunks']} passages "
        f"({counts['skipped']} files skipped)"
    )
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    """Searches the bulletins the way Claude's search_bulletins tool does."""
    print(bulletins.search(args.query))
    return 0


def cmd_traces(args: argparse.Namespace) -> int:
    """Summarises every traced question so far."""
    for name, value in tracing.summary(tracing.read()).items():
        print(f"{name:<20} {value}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    """Scores an answerer on the evaluation questions. Exit code 1 below --min-score."""
    questions = evaluation.load_questions(include_bulletins=not args.no_bulletins)
    newest_rate = str(database.describe_sync()[2])
    if not args.replay and newest_rate != evaluation.ANSWER_KEY_NEWEST_RATE:
        print(
            f"Warning: the answer key is for the snapshot (newest rate "
            f"{evaluation.ANSWER_KEY_NEWEST_RATE}) but your data's newest rate is {newest_rate}: "
            "questions about the newest day will fail. Run: python -m agent sync --from-snapshot",
            file=sys.stderr,
        )

    if args.replay:
        name, answer_fn = "replay", evaluation.replay_answers(args.replay)
    elif args.answerer == "baseline":
        name = "baseline"

        def answer_fn(question: dict) -> dict:
            return {"answer": baseline.answer(question["question"]), "status": "answered"}

    else:
        name = settings_model_name()
        estimate = len(questions) * assistant.settings.estimated_cost_per_question_usd
        if not args.yes:
            print(
                f"This asks Claude {len(questions)} questions: roughly ${estimate:.2f} "
                f"(a guess; the real cost is printed at the end). Add --yes to run it.",
                file=sys.stderr,
            )
            return 2

        def answer_fn(question: dict) -> dict:
            answer = assistant.ask(question["question"])
            cost = tracing.answer_cost(answer)
            print(f"  {question['id']}: {answer.status} in {answer.seconds:.1f} s", file=sys.stderr)
            return {
                "answer": answer.text,
                "status": answer.status,
                "seconds": round(answer.seconds, 2),
                "cost_usd": str(cost) if cost is not None else None,
            }

    results = evaluation.run(answer_fn, questions)
    print(evaluation.report(results))
    print(f"Saved to {evaluation.save(results, name)}")
    passed = sum(r.passed for r in results)
    return 1 if args.min_score is not None and passed < args.min_score else 0


def settings_model_name() -> str:
    return f"claude-{assistant.settings.model.removeprefix('claude-')}-{assistant.settings.effort}"


# -------------------------------
# Wiring
# -------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent", description="Zambia data agent")
    commands = parser.add_subparsers(dest="command", required=True)

    sync = commands.add_parser("sync", help="copy the tested tables the agent may read")
    sync.add_argument("--from-snapshot", action="store_true", help="use snapshot/*.parquet")
    sync.add_argument("--warehouse", help="path to the pipeline's warehouse.duckdb")
    sync.set_defaults(handler=cmd_sync)

    commands.add_parser("tables", help="what the agent can see").set_defaults(handler=cmd_tables)

    sql = commands.add_parser("sql", help="run one query through the guardrails")
    sql.add_argument("query")
    sql.set_defaults(handler=cmd_sql)

    ask = commands.add_parser("ask", help="ask Claude a question about the data")
    ask.add_argument("question")
    ask.add_argument("--show-sql", action="store_true", help="print every query it ran")
    ask.set_defaults(handler=cmd_ask)

    index = commands.add_parser("index-bulletins", help="read the bulletin PDFs for searching")
    index.add_argument("--folder", help="folder with the PDFs (default: the pipeline's)")
    index.set_defaults(handler=cmd_index_bulletins)

    search = commands.add_parser("search", help="search the bulletin text")
    search.add_argument("query")
    search.set_defaults(handler=cmd_search)

    commands.add_parser("traces", help="speed, tool calls and cost so far").set_defaults(
        handler=cmd_traces
    )

    evals = commands.add_parser("eval", help="score answers on the evaluation questions")
    evals.add_argument("--answerer", choices=["baseline", "claude"], default="baseline")
    evals.add_argument("--replay", help="score answers saved by an earlier run (free)")
    evals.add_argument("--yes", action="store_true", help="yes, spend money asking Claude")
    evals.add_argument("--no-bulletins", action="store_true", help="skip the 3 'why' questions")
    evals.add_argument("--min-score", type=int, help="exit code 1 if fewer pass (for CI)")
    evals.set_defaults(handler=cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    args = build_parser().parse_args(argv)
    return args.handler(args)
