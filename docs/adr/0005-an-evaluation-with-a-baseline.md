# 0005: An evaluation with a no-AI baseline and free replays

## Context
"It answered my test questions" proves little, and every Claude run costs money.

## Decision
30 fixed questions with answers checked against the data by a test, scored by rules (numbers
within a tolerance, required words, a clear decline). A keyword-rule baseline (12/30) shows
what the LLM adds. Saved runs can be re-scored for free; CI does that for every run kept in
`evals/results/`. Claude runs print an estimated cost and need `--yes`.

## Consequences
- Changes to prompts, effort or models can be compared on the same questions.
- Rule-based scoring is cheap and repeatable but generous (any matching number passes), so
  answers still need reading by a person now and then.
- No test or CI job ever calls Claude.
