# Saved evaluation runs

Copy a run you want to keep here, for example after paying for one:

```powershell
python -m agent eval --answerer claude --yes
copy data\evals\claude-opus-5-5-medium-<date-time>.jsonl evals\results\
```

CI scores every `.jsonl` file in this folder again on each push, for free, so changes to the
questions or the scoring rules are checked against real Claude answers without calling Claude.
