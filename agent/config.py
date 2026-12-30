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
    # The bulletin PDFs the pipeline downloaded, and the search index built from them
    bulletins_dir: Path = Path("../zambia-data-pipeline/data/zamstats")
    bulletins_db_path: Path = Path("data/bulletins.duckdb")

    # -------------------------------
    # Claude (the API key comes from ANTHROPIC_API_KEY, never from this file)
    # -------------------------------
    model: str = "claude-opus-5-5"
    effort: str = "medium"  # low, medium, high, xhigh or max: how hard Claude thinks
    max_tokens: int = 16000  # Per reply; an answer that hits it is marked "incomplete"
    max_steps: int = 8  # Requests per question before we stop (and stop paying)
    tracing: bool = True  # Write every answer to data/traces/<date>.jsonl
    # A rough guess used to warn before an evaluation run (the real cost is measured after)
    estimated_cost_per_question_usd: float = 0.06

    # -------------------------------
    # Guardrails for SQL the model writes
    # -------------------------------
    max_rows: int = 200  # Rows sent back per query (enough to answer, cheap in tokens)
    query_timeout_seconds: float = 10.0  # A query running longer than this is stopped

    # -------------------------------
    # Logging
    # -------------------------------
    log_level: str = "INFO"
    log_json: bool = False


settings = Settings()
