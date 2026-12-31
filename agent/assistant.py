"""
The agent: Claude answers a question by writing SQL, reading the result, and repeating
until it can answer.

    question -> Claude -> run_sql(...) -> result -> Claude -> run_sql(...) -> ... -> answer

We write this loop ourselves (instead of a ready-made agent framework) so every step is
visible: what Claude asked for, what the guardrails said, and when to stop.

Settings that matter (from the Claude API docs, November 2026):
- Model: claude-opus-5-5. Thinking is always on for this model; how hard it thinks is set
  with `effort` (we set it explicitly: its default is "medium").
- Tool choice stays "auto": forcing a tool returns an error on this model. The system prompt
  says when to use the tool, and `strict: true` guarantees the tool input matches the schema.
- The system prompt (instructions + data guide) is cached: it's the same for every question.
- If Claude declines a request (stop_reason "refusal"), the API can retry it on a fallback
  model ("server-side fallback", switched on below). We check stop_reason every time.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import anthropic

from agent import bulletins, data_guide, safe_sql, tracing
from agent.config import settings

log = logging.getLogger("agent.assistant")

INSTRUCTIONS = """\
You answer questions about Zambia's economy using ONLY the data in the tables described below:
Bank of Zambia exchange rates, ZamStats inflation and World Bank indicators.

How to work:
- Use the run_sql tool to look up every number you give. Never answer a number from memory.
- Check what dates exist before assuming (the newest month may not be there yet).
- If a query is refused or fails, read the reason, fix the query and try again.
- For WHY questions (what drove inflation, which prices rose), use search_bulletins: it
  searches the text of ZamStats' monthly bulletins. Quote only what the results say, and cite
  the bulletin and page, for example (ZamStats, The Monthly, October 2026, page 3).
- If the data can't answer the question (a forecast, an opinion, something not in these
  tables or bulletins), say so plainly instead of guessing.

How to answer:
- Start with the answer in one or two sentences, with the number, its unit and its date,
  for example "K20.44 per US dollar on 13 November 2026".
- Then, briefly, how you got it (which table, which months).
- Use plain words. Kwacha amounts as K20.44. Percentages with one decimal place.
"""

NO_CREDENTIALS = (
    "No Claude credentials found. Set ANTHROPIC_API_KEY (create a key at "
    "https://platform.claude.com) or run `ant auth login`, then ask again."
)

RUN_SQL_TOOL = {
    "name": "run_sql",
    "description": (
        "Runs ONE read-only DuckDB SELECT query on the tables described in the system prompt "
        "and returns up to 200 rows as text. Refused queries come back with the reason."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "One DuckDB SELECT statement."},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}


SEARCH_BULLETINS_TOOL = {
    "name": "search_bulletins",
    "description": (
        "Searches the text of ZamStats' monthly bulletins (The Monthly) and returns the 5 best "
        "matching passages, each with its bulletin month and page. Use it for explanations the "
        "tables don't hold, e.g. which prices drove inflation in a given month."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search words, e.g. 'annual inflation October 2026 non-food fuel'.",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}


@dataclass
class Step:
    """One tool call: what was asked, what happened, how long it took."""

    tool: str
    input: dict
    output: str
    ok: bool
    seconds: float


@dataclass
class ModelCall:
    """One request to Claude: how long it took, what it used, why it stopped."""

    seconds: float
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    stop_reason: str


@dataclass
class Answer:
    question: str
    text: str = ""
    status: str = "answered"  # answered, refused, gave_up, incomplete or error
    steps: list[Step] = field(default_factory=list)
    calls: list[ModelCall] = field(default_factory=list)
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    seconds: float = 0.0

    @property
    def sql(self) -> list[str]:
        return [s.input["query"] for s in self.steps if s.tool == "run_sql"]


# -------------------------------
# Talking to Claude
# -------------------------------
def make_client() -> Callable:
    """Builds the function that sends one request to Claude (tests swap in a fake)."""
    client = anthropic.Anthropic()  # Reads ANTHROPIC_API_KEY (or an `ant auth login` profile)
    return client.beta.messages.create


def system_prompt() -> list[dict]:
    return [
        {
            "type": "text",
            "text": INSTRUCTIONS + "\n" + data_guide.render(),
            "cache_control": {"type": "ephemeral"},  # Same for every question: cache it
        }
    ]


def tools() -> list[dict]:
    return [RUN_SQL_TOOL, SEARCH_BULLETINS_TOOL]


def request(messages: list, system: list[dict]) -> dict:
    """Builds everything we send to Claude, except the conversation (it changes every step)."""
    return {
        "model": settings.model,
        "max_tokens": settings.max_tokens,
        "system": system,
        "tools": tools(),
        "messages": messages,
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": settings.effort},
        # If Claude declines, the API retries on a fallback model it picks for that case
        "betas": ["server-side-fallback-2026-07-01"],
        "fallbacks": "default",
    }


# -------------------------------
# Running a tool Claude asked for
# -------------------------------
def run_tool(name: str, tool_input: dict) -> tuple[str, bool]:
    """Returns (text for Claude, ok). Errors go back to Claude so it can fix its query."""
    if name == "search_bulletins":
        return bulletins.search(tool_input["query"]), True
    if name != "run_sql":
        return f"Unknown tool {name!r}.", False
    try:
        return safe_sql.run(tool_input["query"]).as_text(), True
    except safe_sql.UnsafeQuery as error:
        return f"Refused: {error}", False
    except safe_sql.QueryFailed as error:
        return f"Query failed: {error}", False


# -------------------------------
# The loop
# -------------------------------
def ask(question: str, create: Callable | None = None) -> Answer:
    """Answers one question. `create` sends a request to Claude (a fake one in tests)."""
    answer = Answer(question=question)
    started = time.monotonic()
    system = system_prompt()
    messages: list = [{"role": "user", "content": question}]

    try:
        create = create or make_client()  # Inside the try: a missing profile fails right here
        for _ in range(settings.max_steps):
            began = time.monotonic()
            response = create(**request(messages, system))
            count_usage(answer, response, time.monotonic() - began)

            # 1. Claude declined (and so did the fallback, if one ran)
            if response.stop_reason == "refusal":
                answer.status = "refused"
                answer.text = "I can't help with that request."
                break

            # Keep everything Claude said (thinking blocks included) for the next request
            messages.append({"role": "assistant", "content": response.content})

            # 2. Claude wants to run tools: run them all, send all results back together
            if response.stop_reason == "tool_use":
                results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    began = time.monotonic()
                    output, ok = run_tool(block.name, block.input)
                    answer.steps.append(
                        Step(block.name, dict(block.input), output, ok, time.monotonic() - began)
                    )
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": output,
                            "is_error": not ok,
                        }
                    )
                messages.append({"role": "user", "content": results})
                continue

            # 3. Finished (or cut off by max_tokens): keep the text it wrote
            answer.text = "\n".join(b.text for b in response.content if b.type == "text").strip()
            if response.stop_reason == "max_tokens":
                answer.status = "incomplete"
            break
        else:
            answer.status = "gave_up"  # Too many steps: stop rather than loop (and pay) forever
            answer.text = f"I couldn't finish within {settings.max_steps} steps."
    except anthropic.APIError as error:
        answer.status = "error"
        answer.text = f"The Claude API failed: {type(error).__name__}: {error}"
        log.error("question failed: %s", error)
    except anthropic.CredentialsError:
        # A credentials setting points somewhere that doesn't exist (e.g. a missing profile)
        answer.status = "error"
        answer.text = NO_CREDENTIALS
    except TypeError as error:
        # The SDK raises a TypeError (not an APIError) when it finds no credentials at all
        if "authentication" not in str(error):
            raise
        answer.status = "error"
        answer.text = NO_CREDENTIALS

    answer.seconds = time.monotonic() - started
    if settings.tracing:
        tracing.record(answer)
    return answer


def count_usage(answer: Answer, response, seconds: float) -> None:
    usage = response.usage
    call = ModelCall(
        seconds=round(seconds, 3),
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        stop_reason=response.stop_reason,
    )
    answer.calls.append(call)
    answer.model_calls += 1
    answer.input_tokens += call.input_tokens
    answer.output_tokens += call.output_tokens
    answer.cache_read_tokens += call.cache_read_tokens
    answer.cache_write_tokens += call.cache_write_tokens
