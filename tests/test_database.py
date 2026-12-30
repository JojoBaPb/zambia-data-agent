import duckdb
import pytest

from agent import cli, database
from agent.config import settings


def make_pipeline_warehouse(path):
    """A small warehouse shaped like the pipeline's, with tables the agent must NOT get."""
    with duckdb.connect(str(path)) as con:
        for schema in ("raw", "meta"):
            con.execute(f"CREATE SCHEMA {schema}")
        con.execute("CREATE TABLE raw.exchange_rates AS SELECT 'secret raw row' AS x")
        con.execute("CREATE TABLE meta.ingest_runs AS SELECT 'run log' AS x")
        # The real snapshot plays the part of the marts and reference tables
        for table in database.TABLES:
            schema, name = table.split(".")
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            con.execute(
                f"CREATE TABLE {table} AS SELECT * FROM read_parquet(?)",
                [str(settings.snapshot_dir / f"{name}.parquet")],
            )


def tables_in(path) -> set[str]:
    with duckdb.connect(str(path), read_only=True) as con:
        rows = con.execute(
            "SELECT table_schema || '.' || table_name FROM information_schema.tables"
        ).fetchall()
    return {r[0] for r in rows}


def test_sync_from_the_snapshot_builds_every_table(agent_db):
    assert set(database.TABLES) <= tables_in(agent_db)
    with database.connect() as con:
        assert con.execute("SELECT count(*) FROM marts.fct_kwacha_daily").fetchone()[0] > 20_000


def test_sync_from_the_warehouse_copies_only_the_allowed_tables(tmp_path):
    warehouse = tmp_path / "warehouse.duckdb"
    make_pipeline_warehouse(warehouse)

    database.sync_from_warehouse(warehouse)

    copied = tables_in(settings.agent_db_path)
    assert set(database.TABLES) <= copied
    assert "raw.exchange_rates" not in copied and "meta.ingest_runs" not in copied


def test_the_copy_is_read_only(agent_db):
    with database.connect() as con, pytest.raises(duckdb.Error, match="read-only"):
        con.execute("DELETE FROM marts.fct_kwacha_daily")


def test_syncing_again_replaces_the_copy(agent_db):
    first = database.describe_sync()[1]
    database.sync_from_snapshot()
    assert database.describe_sync()[1] >= first
    assert not settings.agent_db_path.with_suffix(".building").exists()


def test_a_failed_sync_keeps_the_old_copy(agent_db, tmp_path):
    before = database.describe_sync()

    with pytest.raises(FileNotFoundError):
        database.sync_from_snapshot(tmp_path / "empty_folder")

    assert database.describe_sync() == before


def test_the_sync_remembers_where_the_data_came_from(agent_db):
    synced_from, _, newest_rate = database.describe_sync()
    assert synced_from.endswith("snapshot")
    assert str(newest_rate) == "2026-11-13"


def test_cli_sync_and_tables(capsys):
    assert cli.main(["sync", "--from-snapshot"]) == 0
    assert cli.main(["tables"]) == 0
    assert "marts.fct_kwacha_daily" in capsys.readouterr().out


def test_cli_sync_without_a_warehouse_explains_what_to_do(tmp_path, capsys):
    assert cli.main(["sync", "--warehouse", str(tmp_path / "nothing.duckdb")]) == 1
    assert "--from-snapshot" in capsys.readouterr().err


def test_no_database_yet_says_run_sync():
    with pytest.raises(FileNotFoundError, match="python -m agent sync"):
        database.connect()
