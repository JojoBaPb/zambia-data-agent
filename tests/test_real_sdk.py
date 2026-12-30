"""
The agent through the REAL Anthropic SDK, with a fake network underneath.

FakeClaude (test_assistant.py) checks our loop. This file checks the part FakeClaude can't:
that the SDK accepts our request (fallbacks, effort, strict tools, cache_control) and turns
the API's JSON into objects our loop can read. Nothing leaves the computer and nothing is paid.
"""

import json

import anthropic
import httpx2

from agent import assistant


def api_reply(content: list[dict], stop_reason: str) -> dict:
    """A Messages API response body, shaped like the real one."""
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 1500,
            "output_tokens": 60,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 3200,
        },
    }


def test_the_sdk_sends_our_request_and_our_loop_reads_its_replies(agent_db):
    replies = [
        api_reply(
            [
                {"type": "text", "text": "Let me look that up."},
                {
                    "type": "tool_use",
                    "id": "toolu_01",
                    "name": "run_sql",
                    "input": {"query": "SELECT max(rate_date) AS newest FROM fct_kwacha_daily"},
                },
            ],
            "tool_use",
        ),
        api_reply(
            [{"type": "text", "text": "The newest rate is from 13 November 2026."}], "end_turn"
        ),
    ]
    sent: list[httpx2.Request] = []

    def network(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json=replies[len(sent) - 1])

    client = anthropic.Anthropic(
        api_key="test-key-not-real",  # The mock transport below means it's never sent anywhere
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(network)),
        max_retries=0,
    )

    answer = assistant.ask("How fresh is the data?", create=client.beta.messages.create)

    # Our loop understood the SDK's objects
    assert answer.status == "answered"
    assert answer.text == "The newest rate is from 13 November 2026."
    assert answer.steps[0].ok and "2026-11-13" in answer.steps[0].output
    assert answer.cache_read_tokens == 6400

    # The SDK sent what the Claude API docs ask for
    first = sent[0]
    body = json.loads(first.content)
    assert first.url.path == "/v1/messages"
    assert "server-side-fallback-2026-07-01" in first.headers["anthropic-beta"]
    assert body["fallbacks"] == "default"
    assert body["output_config"] == {"effort": "medium"}
    assert body["tools"][0]["strict"] is True
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}

    # The second request carries Claude's tool call and our result, in that order
    second = json.loads(sent[1].content)["messages"]
    assert second[1]["content"][1]["type"] == "tool_use"
    assert second[2]["content"][0]["type"] == "tool_result"
    assert "2026-11-13" in second[2]["content"][0]["content"]


def test_no_credentials_gives_a_clear_message(agent_db, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    # An empty config folder: even if this computer has an `ant auth login` profile, it isn't used
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "empty_config"))

    answer = assistant.ask("Anything?")  # The agent's normal client, from the environment

    assert answer.status == "error"
    assert answer.text == assistant.NO_CREDENTIALS
