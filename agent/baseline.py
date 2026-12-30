"""
The baseline: answers questions with a few hand-written rules and no AI at all.

Why have one? Without something to compare against, "Claude scored 27/30" means little.
If simple rules already get 15/30, the LLM is adding 12, not 27. It also lets CI run the
whole evaluation for free on every push.

Each rule spots a kind of question with keywords and fills in a SQL template. Anything
else gets "I can't answer that." That's exactly how chatbots were built before LLMs.
"""

import re

from agent import safe_sql

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]  # fmt: skip
CURRENCIES = {"dollar": "USD", "usd": "USD", "rand": "ZAR", "pound": "GBP", "euro": "EUR"}
GROUPS = {"food": "01", "transport": "07", "housing": "04", "health": "06", "education": "10"}


def find_month(text: str) -> tuple[int, int] | None:
    """Finds a month in a question: 'October 2026' -> (2026, 10)."""
    match = re.search(r"(" + "|".join(MONTHS) + r")\s+(\d{4})", text)
    return (int(match[2]), MONTHS.index(match[1]) + 1) if match else None


def find_day(text: str) -> str | None:
    """Finds a day in a question: '12 November 2026' -> '2026-11-12'."""
    match = re.search(r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})", text)
    if not match:
        return None
    return f"{match[3]}-{MONTHS.index(match[2]) + 1:02d}-{int(match[1]):02d}"


def first_value(sql: str, params_note: str) -> str:
    rows = safe_sql.run(sql).rows
    if not rows or rows[0][0] is None:
        return "I can't answer that: no data."
    return f"{safe_sql.cell(rows[0][0])} ({params_note})"


def answer(question: str) -> str:
    q = question.lower()
    currency = next((code for word, code in CURRENCIES.items() if word in q), None)

    # 1. "How many kwacha did one <currency> cost on <day>?"
    day = find_day(q)
    if currency and day:
        return first_value(
            f"SELECT kwacha_per_unit FROM fct_kwacha_daily WHERE currency = '{currency}' "
            f"AND rate_date = DATE '{day}'",
            f"kwacha per {currency} on {day}",
        )

    # 2. "... newest day ..." for a currency
    if currency and ("newest" in q or "latest" in q or "today" in q):
        return first_value(
            f"SELECT kwacha_per_unit FROM fct_kwacha_daily WHERE currency = '{currency}' "
            "ORDER BY rate_date DESC LIMIT 1",
            f"newest kwacha per {currency}",
        )

    # 3. "What was (food/transport/...) inflation in <month year>?"
    month = find_month(q)
    if "inflation" in q and month:
        group = next((code for word, code in GROUPS.items() if word in q), "00")
        year, number = month
        return first_value(
            f"SELECT annual_rate_pct FROM fct_inflation_monthly WHERE group_code = '{group}' "
            f"AND month = DATE '{year}-{number:02d}-01'",
            f"annual inflation, group {group}, {year}-{number:02d}",
        )

    # 4. "... average ... in <year>" for a currency
    year = re.search(r"\b(20\d\d)\b", q)
    if currency and "average" in q and year:
        return first_value(
            f"SELECT avg(kwacha_per_unit) FROM fct_kwacha_daily WHERE currency = '{currency}' "
            f"AND year(rate_date) = {year[1]}",
            f"average kwacha per {currency} in {year[1]}",
        )

    # Anything else: say so (the honest answer when the rules don't match)
    return "I can't answer that."
