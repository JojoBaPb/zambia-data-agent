import anthropic
import httpx2

from agent import assistant
from agent.config import settings
from tests.fake_claude import FakeClaude, Reply, refuses, runs_sql, says

LATEST_USD = (
    "SELECT rate_date, kwacha_per_unit FROM fct_kwacha_daily "
    "WHERE currency = 'USD' ORDER BY rate_date DESC LIMIT 1"
)


# -------------------------------
# What we send
# -------------------------------
def test_the_request_follows_the_claude_api_rules(agent_db):
    claude = FakeClaude(says("Hello"))
    assistant.ask("Hi", create=claude)

    request = claude.requests[0]
    assert request["model"] == settings.model == "claude-opus-5-5"
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "medium"}
    assert "tool_choice" not in request  # Forcing a tool is an error on this model
    assert [t["name"] for t in request["tools"]] == ["run_sql", "search_bulletins"]
    assert all(t["strict"] for t in request["tools"])
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]


def test_the_system_prompt_has_the_rules_and_the_data_guide_and_is_cached(agent_db):
    claude = FakeClaude(says("Hello"))
    assistant.ask("Hi", create=claude)

    (system,) = claude.requests[0]["system"]
    assert system["cache_control"] == {"type": "ephemeral"}
    assert "Never answer a number from memory" in system["text"]
    assert "## marts.fct_kwacha_daily" in system["text"]


def test_the_system_prompt_is_identical_for_every_question(agent_db):
    # Prompt caching only works if the prefix doesn't change by a single byte
    claude = FakeClaude(says("a"), says("b"))
    assistant.ask("First question", create=claude)
    assistant.ask("Second question", create=claude)
    assert claude.requests[0]["system"] == claude.requests[1]["system"]


# -------------------------------
# The loop
# -------------------------------
def test_a_question_answered_with_one_query(agent_db):
    claude = FakeClaude(
        runs_sql(LATEST_USD),
        says("K20.42 per US dollar on 13 November 2026."),
    )

    answer = assistant.ask("How many kwacha for a dollar today?", create=claude)

    assert answer.status == "answered"
    assert answer.text == "K20.42 per US dollar on 13 November 2026."
    assert answer.sql == [LATEST_USD]
    (result,) = claude.tool_results(2)  # What Claude saw from the database
    assert "2026-11-13" in result["content"] and result["is_error"] is False


def test_claude_sees_its_own_tool_call_before_the_result(agent_db):
    claude = FakeClaude(runs_sql(LATEST_USD), says("Done."))
    assistant.ask("Latest rate?", create=claude)

    messages = claude.requests[1]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[1]["content"][1].type == "tool_use"
    assert messages[2]["content"][0]["tool_use_id"] == "toolu_0"


def test_several_queries_in_one_reply_go_back_in_one_message(agent_db):
    claude = FakeClaude(
        runs_sql("SELECT 1 AS a", "SELECT 2 AS b"),
        says("Both done."),
    )
    assistant.ask("Two things?", create=claude)

    assert [r["tool_use_id"] for r in claude.tool_results(2)] == ["toolu_0", "toolu_1"]


def test_a_refused_query_goes_back_to_claude_who_fixes_it(agent_db):
    claude = FakeClaude(
        runs_sql("SELECT * FROM raw.exchange_rates"),
        runs_sql(LATEST_USD),
        says("K20.42."),
    )

    answer = assistant.ask("Latest dollar rate?", create=claude)

    (refusal,) = claude.tool_results(2)
    assert refusal["is_error"] is True
    assert "not available" in refusal["content"] and "marts.fct_kwacha_daily" in refusal["content"]
    assert [step.ok for step in answer.steps] == [False, True]
    assert answer.status == "answered"


def test_a_failing_query_goes_back_with_the_database_error(agent_db):
    claude = FakeClaude(runs_sql("SELECT usd FROM fct_kwacha_daily"), says("Sorry."))
    assistant.ask("?", create=claude)

    (result,) = claude.tool_results(2)
    assert result["is_error"] and result["content"].startswith("Query failed:")


def test_too_many_steps_stops_the_loop(agent_db, monkeypatch):
    monkeypatch.setattr(settings, "max_steps", 3)
    claude = FakeClaude(*[runs_sql("SELECT 1 AS x") for _ in range(3)])

    answer = assistant.ask("Loop forever?", create=claude)

    assert answer.status == "gave_up" and len(claude.requests) == 3


def test_a_refusal_is_reported_not_crashed(agent_db):
    answer = assistant.ask("Something Claude won't do", create=FakeClaude(refuses()))
    assert answer.status == "refused" and answer.text


def test_running_out_of_tokens_is_marked_incomplete(agent_db):
    cut_off = Reply(says("K20.4").content, "max_tokens")
    answer = assistant.ask("?", create=FakeClaude(cut_off))
    assert answer.status == "incomplete" and answer.text == "K20.4"


def test_token_use_is_added_up_over_every_call(agent_db):
    claude = FakeClaude(
        runs_sql(LATEST_USD),
        says("K20.42.", input_tokens=1200, output_tokens=40, cache_read_input_tokens=3000),
    )
    answer = assistant.ask("?", create=claude)

    assert answer.model_calls == 2
    assert (answer.input_tokens, answer.output_tokens) == (2200, 140)
    assert answer.cache_read_tokens == 3000


def test_an_api_failure_becomes_an_error_answer(agent_db):
    def broken(**request):
        raise anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api"))

    answer = assistant.ask("?", create=broken)

    assert answer.status == "error" and "APIConnectionError" in answer.text


def test_an_unknown_tool_name_is_an_error_for_claude(agent_db):
    assert assistant.run_tool("delete_everything", {}) == (
        "Unknown tool 'delete_everything'.",
        False,
    )


def test_an_empty_final_reply_gives_empty_text(agent_db):
    answer = assistant.ask("?", create=FakeClaude(Reply([], "end_turn")))
    assert answer.status == "answered" and answer.text == ""


def test_cli_ask_prints_the_answer_and_the_sql(agent_db, monkeypatch, capsys):
    from agent import cli

    claude = FakeClaude(runs_sql(LATEST_USD), says("K20.42 per US dollar."))
    monkeypatch.setattr(assistant, "make_client", lambda: claude)

    assert cli.main(["ask", "Dollar rate?", "--show-sql"]) == 0
    out = capsys.readouterr().out
    assert "K20.42 per US dollar." in out and LATEST_USD in out
