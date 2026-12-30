"""
The agent's own database: a copy of the pipeline's tested tables, and nothing else.

Why a copy instead of reading the pipeline's warehouse directly?
1. Least privilege by construction: raw tables, the run log and anything added to the
   warehouse later simply aren't in this file, so no question can ever reach them.
2. No waiting: the pipeline can write to its warehouse while the agent answers questions
   (DuckDB lets only one process hold a file that is being written).
3. Reproducible answers: the copy changes only when you run `sync`.
"""

import logging
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from agent.config import settings

log = logging.getLogger("agent.database")

# The only tables the agent may see: the pipeline's marts (tested by dbt) and the
# small reference lists. Order matters only for printing.
TABLES = [
    "marts.fct_kwacha_daily",
    "marts.fct_kwacha_monthly",
    "marts.fct_inflation_monthly",
    "marts.mart_inflation_vs_kwacha",
    "marts.fct_country_indicators",
    "reference.cpi_groups",
    "reference.countries",
    "reference.indicators",
]


# -------------------------------
# Building the copy
# -------------------------------
def sync_from_warehouse(source: Path | None = None) -> dict[str, int]:
    """Copies the allowed tables out of the pipeline's warehouse (opened read-only)."""
    source = Path(source or settings.pipeline_warehouse_path)
    if not source.exists():
        raise FileNotFoundError(f"no pipeline warehouse at {source}")

    def copy(con: duckdb.DuckDBPyConnection, table: str) -> None:
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM pipeline.{table}")

    return _build(copy, attach=source)


def sync_from_snapshot(folder: Path | None = None) -> dict[str, int]:
    """Builds the copy from the Parquet snapshot kept in this repository."""
    folder = Path(folder or settings.snapshot_dir)

    def copy(con: duckdb.DuckDBPyConnection, table: str) -> None:
        path = folder / f"{table.split('.')[1]}.parquet"
        if not path.exists():
            raise FileNotFoundError(f"snapshot file missing: {path}")
        con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_parquet(?)", [str(path)])

    return _build(copy, attach=None)


def _build(copy, attach: Path | None) -> dict[str, int]:
    """
    Builds the new database in a temporary file and only then swaps it in, so a failed
    sync leaves the old copy untouched and nobody ever sees half a database.
    """
    target = settings.agent_db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    building = target.with_suffix(".building")
    building.unlink(missing_ok=True)

    counts = {}
    with duckdb.connect(str(building)) as con:
        if attach:
            con.execute("ATTACH ? AS pipeline (READ_ONLY)", [str(attach)])
        for schema in sorted({t.split(".")[0] for t in TABLES}):
            con.execute(f"CREATE SCHEMA {schema}")
        for table in TABLES:
            copy(con, table)
            counts[table] = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        con.execute("CREATE SCHEMA meta")
        con.execute(
            "CREATE TABLE meta.sync AS SELECT ? AS synced_from, ? AS synced_at, "
            "(SELECT max(rate_date) FROM marts.fct_kwacha_daily) AS newest_rate",
            [str(attach or settings.snapshot_dir), datetime.now(UTC)],
        )

    building.replace(target)  # The swap: one rename
    log.info("agent database ready: %d tables", len(counts))
    return counts


# -------------------------------
# Reading it
# -------------------------------
def connect() -> duckdb.DuckDBPyConnection:
    """Opens the agent's copy read-only (it's never written to except by `sync`)."""
    if not settings.agent_db_path.exists():
        raise FileNotFoundError(
            f"no agent database at {settings.agent_db_path}: run `python -m agent sync` first"
        )
    return duckdb.connect(str(settings.agent_db_path), read_only=True)


def describe_sync() -> tuple:
    """Retrieves where the copy came from, when, and how fresh its data is."""
    with connect() as con:
        return con.execute("SELECT synced_from, synced_at, newest_rate FROM meta.sync").fetchone()
