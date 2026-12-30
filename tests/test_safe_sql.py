import time

import duckdb
import pytest

from agent import safe_sql
from agent.safe_sql import QueryFailed, UnsafeQuery


# -------------------------------
# Layer 2: the SQL check, on its own
# -------------------------------
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM marts.fct_kwacha_daily",
        "SELECT * FROM fct_kwacha_daily",  # Without the schema
        "select currency, avg(kwacha_per_unit) from fct_kwacha_daily group by 1",
        "WITH usd AS (SELECT * FROM fct_kwacha_daily WHERE currency = 'USD') SELECT * FROM usd",
        "SELECT * FROM fct_inflation_monthly i JOIN reference.cpi_groups g USING (group_code)",
        "SELECT 1 AS a UNION ALL SELECT 2",
        "SELECT max(month) FROM mart_inflation_vs_kwacha;",  # A trailing semicolon is fine
    ],
)
def test_ordinary_questions_pass_the_check(sql):
    assert safe_sql.check(sql) == sql


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("DROP TABLE marts.fct_kwacha_daily", "only SELECT"),
        ("DELETE FROM fct_kwacha_daily", "only SELECT"),
        ("SELECT 1; DROP TABLE fct_kwacha_daily", "exactly one statement"),
        ("ATTACH 'warehouse.duckdb' AS w", "only SELECT"),
        ("COPY (SELECT 1) TO 'leak.csv'", "only SELECT"),
        ("PRAGMA show_tables", "only SELECT"),
        ("INSTALL httpfs", "only SELECT"),
        ("SELECT * FROM read_csv('C:/Windows/win.ini')", "table functions"),
        ("SELECT * FROM fct_kwacha_daily, read_parquet('x.parquet')", "table functions"),
        ("SELECT * FROM range(1000000000)", "table functions"),
        ("SELECT * FROM 'secrets.csv'", "not available"),
        ("SELECT * FROM raw.exchange_rates", "not available"),
        ("SELECT * FROM meta.sync", "not available"),
        ("SELECT * FROM information_schema.tables", "not available"),
        ("SELECT * FROM fct_kwacha_daily WHERE rate_date >", "could not parse"),
    ],
)
def test_dangerous_or_broken_sql_is_refused_with_a_reason(sql, reason):
    with pytest.raises(UnsafeQuery, match=reason):
        safe_sql.check(sql)


def test_the_refusal_lists_the_tables_the_model_can_use():
    with pytest.raises(UnsafeQuery) as caught:
        safe_sql.check("SELECT * FROM exchange_rates")
    assert "marts.fct_kwacha_daily" in str(caught.value)


# -------------------------------
# Layer 1: the connection, even if the check had a hole
# -------------------------------
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('C:/Windows/win.ini')",
        "ATTACH 'other.duckdb' AS other",
        "COPY (SELECT 1) TO 'leak.csv'",
        "INSTALL httpfs",
        "SET enable_external_access = true",
    ],
)
def test_the_connection_blocks_file_access_on_its_own(agent_db, sql, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    duckdb.connect("other.duckdb").close()  # A real file: ATTACH must fail for the right reason
    with safe_sql.connect() as con, pytest.raises(duckdb.Error):
        con.execute(sql)  # Straight to DuckDB: no check() in front
    assert not (tmp_path / "leak.csv").exists()


@pytest.mark.parametrize("sql", ["SET memory_limit = '100GB'", "SET threads = 64"])
def test_settings_are_locked(agent_db, sql):
    # Without lock_configuration, SQL could raise DuckDB's own limits (a way to hog the machine)
    with safe_sql.connect() as con, pytest.raises(duckdb.Error, match="Cannot change"):
        con.execute(sql)


def test_the_connection_cannot_write(agent_db):
    with safe_sql.connect() as con, pytest.raises(duckdb.Error):
        con.execute("DELETE FROM marts.fct_kwacha_daily")


# -------------------------------
# Running queries
# -------------------------------
def test_a_real_question_gets_a_real_answer(agent_db):
    result = safe_sql.run(
        "SELECT kwacha_per_unit FROM fct_kwacha_daily "
        "WHERE currency = 'USD' AND rate_date = DATE '2012-12-28'"
    )
    # 5,146.61 old kwacha per dollar on 28 Dec 2012, shown in new kwacha
    assert result.columns == ["kwacha_per_unit"]
    assert result.as_text().splitlines()[1] == "5.14661111111"


def test_big_answers_are_cut_to_max_rows(agent_db):
    result = safe_sql.run("SELECT * FROM fct_kwacha_daily", max_rows=5)

    assert len(result.rows) == 5 and result.truncated
    assert "only the first 5 rows" in result.as_text()


def test_a_wrong_column_is_a_clear_error_not_a_crash(agent_db):
    with pytest.raises(QueryFailed, match="usd_rate"):
        safe_sql.run("SELECT usd_rate FROM fct_kwacha_daily")


def test_a_runaway_query_is_stopped(agent_db):
    started = time.monotonic()
    with pytest.raises(QueryFailed, match="longer than"):
        # 20,688 x 20,688 x 20,688 rows: it would run for hours
        safe_sql.run(
            "SELECT count(*) FROM fct_kwacha_daily a, fct_kwacha_daily b, fct_kwacha_daily c",
            timeout_seconds=0.5,
        )
    assert time.monotonic() - started < 10


def test_no_rows_says_so(agent_db):
    result = safe_sql.run("SELECT * FROM fct_kwacha_daily WHERE currency = 'XYZ'")
    assert result.rows == [] and "(no rows)" in result.as_text()


def test_cli_sql_answers_and_refuses(agent_db, capsys):
    from agent import cli

    assert cli.main(["sql", "SELECT count(*) AS n FROM cpi_groups"]) == 0
    assert cli.main(["sql", "DROP TABLE cpi_groups"]) == 2
    captured = capsys.readouterr()
    assert "13" in captured.out and "REFUSED: only SELECT" in captured.err
