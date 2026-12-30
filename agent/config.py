from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Holds agent settings. Every value can be overridden with an
    environment variable or a .env file.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # -------------------------------
    # Data
    # -------------------------------
    data_dir: Path = Path("data")
    # The agent's own copy of the tested marts (never the pipeline's raw tables)
    agent_db_path: Path = Path("data/agent.duckdb")
    # Where `sync` copies from: the Zambia Data Pipeline's warehouse...
    pipeline_warehouse_path: Path = Path("../zambia-data-pipeline/data/warehouse.duckdb")
    # ...or the Parquet snapshot in this repository (13 November 2026), for CI and first runs
    snapshot_dir: Path = Path("snapshot")

    # -------------------------------
    # Logging
    # -------------------------------
    log_level: str = "INFO"
    log_json: bool = False


settings = Settings()
