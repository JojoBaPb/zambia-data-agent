"""Shared test setup.

Every test gets its own data folder, and `agent_db` gives a test the real 13 November 2026
snapshot as the agent's database, so tests never touch your real data/ folder.
"""

from pathlib import Path

import pytest

from agent import database
from agent.config import settings

SNAPSHOT = Path(__file__).resolve().parent.parent / "snapshot"


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "agent_db_path", tmp_path / "data" / "agent.duckdb")
    monkeypatch.setattr(settings, "snapshot_dir", SNAPSHOT)
    monkeypatch.setattr(settings, "bulletins_db_path", tmp_path / "data" / "bulletins.duckdb")


@pytest.fixture
def agent_db():
    """The agent's database, built from the snapshot in this repository."""
    database.sync_from_snapshot()
    return settings.agent_db_path
