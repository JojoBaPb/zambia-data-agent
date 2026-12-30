"""
A pretend Claude for tests: it plays back a script of replies and records every request.

Real Claude costs money and gives a slightly different answer each time, so tests check the
LOOP (what we send, how we handle each kind of reply) with replies we write ourselves.
The objects only have the attributes the agent reads, shaped like the SDK's.
"""

from dataclasses import dataclass, field


@dataclass
class Block:
    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict = field(default_factory=dict)


@dataclass
class Usage:
    input_tokens: int = 1000
    output_tokens: int = 100
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class Reply:
    content: list[Block]
    stop_reason: str
    usage: Usage = field(default_factory=Usage)


def says(text: str, **usage) -> Reply:
    """Claude answers with text and stops."""
    return Reply([Block("text", text=text)], "end_turn", Usage(**usage))


def runs_sql(*queries: str, note: str = "Let me check.") -> Reply:
    """Claude asks to run one or more queries (in one reply)."""
    blocks = [Block("text", text=note)]
    blocks += [
        Block("tool_use", id=f"toolu_{i}", name="run_sql", input={"query": q})
        for i, q in enumerate(queries)
    ]
    return Reply(blocks, "tool_use")


def refuses() -> Reply:
    return Reply([], "refusal")


class FakeClaude:
    def __init__(self, *replies: Reply):
        self.replies = list(replies)
        self.requests: list[dict] = []

    def __call__(self, **request) -> Reply:
        # Copy the messages: the agent keeps appending to the same list
        self.requests.append({**request, "messages": list(request["messages"])})
        if not self.replies:
            raise AssertionError("FakeClaude ran out of scripted replies")
        return self.replies.pop(0)

    def tool_results(self, request_number: int) -> list[dict]:
        """The tool_result blocks sent in a given request (1 = the first request)."""
        last = self.requests[request_number - 1]["messages"][-1]
        return [block for block in last["content"] if block["type"] == "tool_result"]
