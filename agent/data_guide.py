"""
The data guide: what the model knows about the tables before it writes any SQL.

A model can only write good SQL for tables it understands. Column names alone don't say that
"kwacha_per_unit going up" means a WEAKER kwacha, or that October 2026 is stored as
2026-10-01. So the guide (data_guide.yaml) explains every table and column, and adds what the
data actually covers right now (first and last dates), read from the database.

The guide goes into the system prompt. It only changes when the data is synced again, so the
prompt stays the same from question to question (which makes prompt caching work).
"""

from pathlib import Path

import yaml

from agent import database

GUIDE_FILE = Path(__file__).with_name("data_guide.yaml")

# What the data covers, worked out from the database each time the guide is built
COVERAGE_SQL = {
    "marts.fct_kwacha_daily": "SELECT min(rate_date), max(rate_date) FROM {table}",
    "marts.fct_kwacha_monthly": "SELECT min(month), max(month) FROM {table}",
    "marts.fct_inflation_monthly": "SELECT min(month), max(month) FROM {table}",
    "marts.mart_inflation_vs_kwacha": "SELECT min(month), max(month) FROM {table}",
    "marts.fct_country_indicators": "SELECT min(year), max(year) FROM {table}",
}


def load() -> dict:
    return yaml.safe_load(GUIDE_FILE.read_text(encoding="utf-8"))


def database_columns() -> dict[str, list[tuple[str, str]]]:
    """Retrieves {table: [(column, type), ...]} for every allowed table, from the database."""
    with database.connect() as con:
        columns: dict[str, list[tuple[str, str]]] = {}
        for table in database.TABLES:
            schema, name = table.split(".")
            columns[table] = con.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position",
                [schema, name],
            ).fetchall()
    return columns


def coverage() -> dict[str, tuple]:
    with database.connect() as con:
        return {
            table: con.execute(sql.format(table=table)).fetchone()
            for table, sql in COVERAGE_SQL.items()
        }


def render() -> str:
    """Renders the guide as plain text for the system prompt."""
    guide = load()
    columns = database_columns()
    spans = coverage()

    lines = ["# Tables you can query (DuckDB SQL)", ""]
    for table, info in guide["tables"].items():
        lines.append(f"## {table}")
        lines.append(f"{info['about'].strip()} Grain: {info['grain'].strip()}")
        if table in spans:
            first, last = spans[table]
            lines.append(f"Data from {first} to {last}.")
        for column, data_type in columns[table]:
            meaning = " ".join(str(info["columns"][column]).split())
            lines.append(f"- {column} ({data_type}): {meaning}")
        lines.append("")
    lines.append("# Rules")
    lines += [f"- {rule}" for rule in guide["rules"]]
    return "\n".join(lines)
