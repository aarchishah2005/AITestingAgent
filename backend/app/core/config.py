from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

TMP_DIRNAME = ".tmp"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "UML + Testing Platform"
    cors_origins: list[str] = ["http://localhost:5173"]

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db: str = "uml_testing"
    redis_url: str = "redis://localhost:6379/0"

    workspaces_dir: Path = Path("/workspaces")
    max_upload_bytes: int = 50 * 1024 * 1024
    max_uncompressed_bytes: int = 200 * 1024 * 1024
    max_single_file_bytes: int = 20 * 1024 * 1024
    max_files: int = 5000

    workspace_ttl_seconds: int = 3600
    cleanup_interval_seconds: int = 300
    cleanup_in_api: bool = True

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    # Week 2: parser
    max_parse_bytes: int = 1_000_000

    # Week 2: sandbox
    sandbox_image: str = "uml-sandbox-node20:latest"
    sandbox_allow_install_network: bool = True
    sandbox_install_network: str = "bridge"
    sandbox_install_ignore_scripts: bool = True
    sandbox_install_timeout_seconds: int = 300
    sandbox_default_timeout_seconds: int = 120
    sandbox_default_mem: str = "768m"
    sandbox_default_cpu: float = 1.0
    sandbox_pids_limit: int = 256
    sandbox_max_output_bytes: int = 200_000

    # Week 3: LLM
    gemini_thinking_budget: int | None = None  # unset = model default; 0 disables thinking (cheapest)
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 4
    llm_backoff_base_seconds: float = 1.0
    llm_backoff_max_seconds: float = 30.0
    llm_temperature: float = 0.2
    llm_max_output_tokens: int = 8192
    llm_cache_enabled: bool = True
    llm_cache_ttl_seconds: int = 30 * 24 * 3600

    # Week 3: feature detection
    feature_max_clusters: int = 60
    feature_shared_min_clusters: int = 3

    # Week 5: agents
    agent_max_concurrency: int = 2
    agent_run_timeout_seconds: int = 900
    agent_unit_max_targets: int = 5
    agent_unit_max_source_bytes: int = 20_000
    agent_static_max_issues: int = 500


@lru_cache
def get_settings() -> Settings:
    return Settings()