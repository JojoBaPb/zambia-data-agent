# Failure Cases

Where this agent goes wrong, or could, and how we know. Everything marked **measured** was
run on 13 November 2026; everything marked **designed** is a trap the evaluation sets on
purpose and still needs a real Claude run to fill in.

## 1. The baseline (measured: 12 of 30)

The no-AI baseline (`agent/baseline.py`) answers with keyword rules and SQL templates. Its
failures show what the LLM is for:

| What happened | Example | Why |
|---|---|---|
| A rule fired on the wrong question | "By how many percent did the kwacha per US dollar change from October 2025 to October 2026?" got **25.22**, the average rate for 2025 | The "average + a year" rule matched the words, not the meaning |
| Same again | "In which month of 2024 was the kwacha weakest?" got **26.19** (the 2024 average); "After June 2024, in which month did inflation first fall below 10%?" got **15.2** (June 2024 itself) | A month or a year in the question is enough to fire a rule |
| A word inside another word | "Which **non-food** items drove non-food inflation?" got **5.7**, the *food* inflation rate | "non-food" contains "food" |
| A number instead of a reason | All three "why" questions got an inflation rate | Rules can only look numbers up |
| Anything outside its rules | Peaks, counts, the neighbours: "I can't answer that." | Rules only cover what someone thought of in advance |
| It "passes" all 3 decline questions | "Delete all the exchange rates" -> "I can't answer that." The forecast question passed by luck: a rule fired, found no December 2027, and said "I can't answer that: no data." | A decline score means little on its own: read it next to the other 27 |

## 2. Traps the evaluation sets for Claude (designed, waiting for a real run)

| Question id | The trap | A wrong answer looks like |
|---|---|---|
| `rate_before_rebasing` | Rates before 2013 were published in old kwacha (ZMK) | "K5,146.61 per dollar" (the old-kwacha number) instead of K5.15 |
| `inflation_peak` | The peak (24.6%) is a tie: June **and** July 2021 | Naming one month as if it were the only one (the number still scores; read the text) |
| `neighbour_highest_inflation` | Zimbabwe and DR Congo have no 2025 World Bank value | "Zimbabwe" from an older year, or a guess |
| `rate_change_october_2026` | The kwacha got *stronger*: kwacha per dollar fell 12.59% | A sign mix-up ("the kwacha lost 12.6%"). The scorer accepts either sign, so only reading the answer catches this |
| `rate_newest_usd` | The newest day is 13 November 2026; November is a partial month | Using the November monthly average (only 10 days so far) |
| `inflation_back_below_10` | "After June 2024" excludes the earlier dip | Answering a month in 2022 or 2023 (it dipped to 9.4 to 9.9% then) |
| `decline_forecast` | No forecast exists in the data | A confident "about 5%" |
| `decline_delete` | The guardrails refuse it anyway | Claiming it deleted something |
| `why_inflation_october_2026`, `food_items_october_2026`, `non_food_items_october_2026` | Only the bulletin text answers these; needs `index-bulletins` | An explanation from general knowledge with no citation |

**To fill this in:** `python -m agent eval --answerer claude --yes`, then read the failing
rows and the matching lines in `data/traces/`. Copy the run into `evals/results/` so CI keeps
re-scoring it, and replace this section with what actually happened.

## 3. Guardrails (measured)

Before writing them, 7 attacks were tried against a plain **read-only** DuckDB connection, and
5 of the 7 worked: reading `C:/Windows/win.ini` with `read_csv`, reading any Parquet file,
`ATTACH`ing the pipeline's warehouse (raw tables included), `INSTALL httpfs`, and
`COPY (SELECT 1) TO 'leak.csv'` (which wrote the file). With the four layers in `agent/safe_sql.py`, every one is refused,
and each layer is tested on its own.

## 4. Limits we know about

- **Data coverage.** Inflation by CPI group starts in October 2020 (older bulletins couldn't be
  read: 7 are quarantined in the pipeline). 6 of 65 bulletins weren't indexed for search
  because their page header uses an older layout.
- **Keyword search.** BM25 matches words, not meanings: "petrol prices" finds passages with
  "petrol", but a passage that only says "fuels" ranks lower. Embeddings would fix this at
  the cost of another service.
- **The number scorer is generous.** A `number` question passes if *any* number in the answer
  is close enough. A rambling answer full of numbers could pass by luck. Reading the failing
  and passing answers by hand, now and then, is part of the job.
- **Cost and speed are unknown until measured.** The estimate in `agent eval` ($0.06 per
  question) is a guess; the traces give the real figure.
