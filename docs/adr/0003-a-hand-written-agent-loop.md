# 0003: A hand-written agent loop

## Context
The Anthropic SDK has a tool runner, and there are agent frameworks. This is a learning
project, and the loop is where most of the interesting decisions live.

## Decision
`agent/assistant.py` writes the loop out: send, check `stop_reason`, run tools, send all
results back in one message, stop after 8 requests. Model `claude-opus-5-5` with effort set
explicitly, `tool_choice` auto with strict tool schemas (forcing a tool is an error on this
model), a cached system prompt, and server-side fallback on refusals.

## Consequences
- Every step is visible and tested (a scripted fake Claude, plus the real SDK over a fake
  network to prove the request is accepted).
- More code to own than the tool runner. Worth it here; in a product the runner would do.
