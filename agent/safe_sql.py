"""
Running SQL that somebody else wrote (a language model), safely.

Measured on this project before writing any of this: a plain read-only DuckDB connection
still let SQL read C:/Windows/win.ini, attach the pipeline's warehouse (raw tables and all),
install extensions, and even write a file with COPY ... TO. Read-only is not the same as safe.

So every query passes four checks, each enough on its own for some attacks:

1. The connection itself is locked down: read-only, no file or network access
   (enable_external_access=false), and settings can't be changed back (lock_configuration).
2. The SQL is parsed and checked BEFORE it runs: exactly one SELECT, and every table it
   names is on the allow-list. Table functions like read_csv(...) are refused.
3. At most `max_rows` rows come back (the model doesn't need 20,000 rows to answer).
4. A query that runs longer than `timeout_seconds` is interrupted.
"""

import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import duckdb
import sqlglot
from sqlglot import exp

from agent import database
from agent.config import settings

ALLOWED = {tuple(table.split(".")) for table in database.TABLES}  # {("marts", "fct_..."), ...}
ALLOWED_NAMES = {name for _, name in ALLOWED}


class UnsafeQuery(Exception):
    """The SQL was refused before running. The message says why, for the model to fix it."""


class QueryFailed(Exception):
    """The SQL was allowed but DuckDB couldn't run it (a typo, a wrong column, a timeout)."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    truncated: bool = False  # True when there were more than max_rows rows
    sql: str = ""
    notes: list[str] = field(default_factory=list)

    def as_text(self) -> str:
        """Formats a compact, readable table for the model (and for people reading traces)."""
        lines = [" | ".join(self.columns)]
        lines += [" | ".join(_cell(v) for v in row) for row in self.rows]
        if self.truncated:
            lines.append(f"(only the first {len(self.rows)} rows are shown)")
        if not self.rows:
            lines.append("(no rows)")
        return "\n".join(lines)


def _cell(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")  # 20.4248000000000 -> 20.4248
    return str(value)


# -------------------------------
# 1. The locked-down connection
# -------------------------------
def connect() -> duckdb.DuckDBPyConnection:
    if not settings.agent_db_path.exists():
        raise FileNotFoundError("no agent database: run `python -m agent sync` first")
    con = duckdb.connect(
        str(settings.agent_db_path),
        read_only=True,
        config={"enable_external_access": False},  # No files, no network, no ATTACH, no COPY TO
    )
    con.execute("SET search_path = 'marts,reference'")  # "fct_kwacha_daily" without "marts."
    con.execute("SET lock_configuration = true")  # From here on, SQL can't switch anything back
    return con


# -------------------------------
# 2. Checking the SQL before it runs
# -------------------------------
def check(sql: str) -> str:
    """Returns the SQL if it's one SELECT over allowed tables; raises UnsafeQuery otherwise."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.ParseError as error:
        raise UnsafeQuery(f"could not parse the SQL: {str(error).splitlines()[0]}") from error

    if len(statements) != 1:
        raise UnsafeQuery(f"send exactly one statement (got {len(statements)})")
    tree = statements[0]
    if not isinstance(tree, exp.Query):  # SELECT, or SELECTs joined with UNION/EXCEPT
        raise UnsafeQuery(f"only SELECT queries are allowed, not {tree.key.upper()}")

    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeQuery(f"table functions are not allowed: {table.this.sql('duckdb')}")
        schema, name = table.db, table.name
        if not schema and name in cte_names:
            continue  # A name defined in this query's own WITH clause
        if (schema, name) in ALLOWED or (not schema and name in ALLOWED_NAMES):
            continue
        raise UnsafeQuery(
            f"table {table.sql('duckdb')!r} is not available. "
            f"Use one of: {', '.join(sorted(database.TABLES))}"
        )
    return sql


# -------------------------------
# 3 + 4. Running it, with a row limit and a timeout
# -------------------------------
def run(sql: str, max_rows: int | None = None, timeout_seconds: float | None = None) -> QueryResult:
    """Checks, then runs one query. Raises UnsafeQuery or QueryFailed."""
    max_rows = max_rows or settings.max_rows
    timeout_seconds = timeout_seconds or settings.query_timeout_seconds
    check(sql)

    with connect() as con:
        timer = threading.Timer(timeout_seconds, con.interrupt)  # Stops a runaway query
        timer.start()
        try:
            cursor = con.execute(f"SELECT * FROM ({sql.strip().rstrip(';')}) LIMIT {max_rows + 1}")
            columns = [d[0] for d in cursor.description]
            rows = [list(r) for r in cursor.fetchall()]
        except duckdb.InterruptException as error:
            raise QueryFailed(
                f"the query took longer than {timeout_seconds:g} s and was stopped"
            ) from error
        except duckdb.Error as error:
            raise QueryFailed(str(error).splitlines()[0]) from error
        finally:
            timer.cancel()

    truncated = len(rows) > max_rows
    return QueryResult(columns=columns, rows=rows[:max_rows], truncated=truncated, sql=sql)
