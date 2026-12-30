import json
from decimal import Decimal

from agent import assistant, tracing
from tests.fake_claude import FakeClaude, runs_sql, says


def test_cost_of_a_question_on_opus():
    # 10,000 input + 1,000 output + 50,000 cached reads + 5,000 cache writes, at $4 / $20 / $0.20,
    # and 1.25 x $4 for writes: 0.04 + 0.02 + 0.01 + 0.025 = $0.095
    assert tracing.cost_usd("claude-opus-5-5", 10_000, 1_000, 50_000, 5_000) == Decimal("0.095000")


def test_a_model_without_a_price_has_no_cost():
    assert tracing.cost_usd("some-other-model", 1, 1, 0, 0) is None


def test_every_answer_is_written_to_todays_trace(agent_db):
    claude = FakeClaude(
        runs_sql("SELECT max(rate_date) AS newest FROM fct_kwacha_daily"),
        says("13 November 2026.", input_tokens=900, output_tokens=30, cache_read_input_tokens=4000),
    )
    assistant.ask("How fresh is the data?", create=claude)

    (entry,) = tracing.read()
    assert entry["question"] == "How fresh is the data?"
    assert entry["status"] == "answered" and entry["model"] == "claude-opus-5-5"
    assert [c["stop_reason"] for c in entry["calls"]] == ["tool_use", "end_turn"]
    assert entry["steps"][0]["input"]["query"].startswith("SELECT max(rate_date)")
    assert Decimal(entry["cost_usd"]) > 0


def test_each_model_call_is_timed_and_counted(agent_db):
    claude = FakeClaude(runs_sql("SELECT 1 AS x"), says("done", input_tokens=500))
    answer = assistant.ask("?", create=claude)

    assert [c.input_tokens for c in answer.calls] == [1000, 500]
    assert all(c.seconds >= 0 for c in answer.calls)
    assert answer.input_tokens == sum(c.input_tokens for c in answer.calls)


def test_tracing_can_be_switched_off(agent_db, monkeypatch):
    monkeypatch.setattr(assistant.settings, "tracing", False)
    assistant.ask("?", create=FakeClaude(says("hi")))
    assert tracing.read() == []


def test_summary_of_several_questions():
    entries = [
        {"status": "answered", "seconds": s, "steps": [1, 2], "cost_usd": "0.05"}
        for s in range(1, 20)
    ] + [{"status": "gave_up", "seconds": 100, "steps": [1] * 8, "cost_usd": "0.30"}]

    result = tracing.summary(entries)

    assert result["questions"] == 20
    assert result["statuses"] == {"answered": 19, "gave_up": 1}
    assert result["median_seconds"] == 10.5
    assert result["p95_seconds"] == 100  # The slow one is what users remember
    assert result["total_cost_usd"] == "1.25"
    assert result["average_cost_usd"] == "0.0625"


def test_the_trace_file_is_one_json_object_per_line(agent_db):
    assistant.ask("one", create=FakeClaude(says("a")))
    assistant.ask("two", create=FakeClaude(says("b")))

    lines = tracing.trace_file().read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["question"] for line in lines] == ["one", "two"]


def test_cli_traces(agent_db, capsys):
    from agent import cli

    assistant.ask("one", create=FakeClaude(says("a")))
    assert cli.main(["traces"]) == 0
    assert "questions            1" in capsys.readouterr().out
