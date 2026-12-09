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
    gemini_model: str = "gemini-2.5-flash"

    # Week 2: parser
    max_parse_bytes: int = 1_000_000

    # Week 2: sandbox
    sandbox_image: str = "uml-sandbox-node20:latest"
    sandbox_allow_install_network: bool = True  # network ONLY for the install step
    sandbox_install_network: str = "bridge"
    sandbox_install_ignore_scripts: bool = True  # blocks postinstall scripts of untrusted deps
    sandbox_install_timeout_seconds: int = 300
    sandbox_default_timeout_seconds: int = 120
    sandbox_default_mem: str = "768m"
    sandbox_default_cpu: float = 1.0
    sandbox_pids_limit: int = 256
    sandbox_max_output_bytes: int = 200_000


@lru_cache
def get_settings() -> Settings:
    return Settings()