from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # Providers
    google_api_key: str | None = None
    serpapi_api_key: str | None = None
    gemini_model_id: str = "gemini-3.5-flash-lite"

    # Research
    max_search_results: int = Field(default=8, ge=3, le=20)
    request_timeout_seconds: int = Field(default=15, ge=1, le=120)
    model_timeout_seconds: int = Field(default=120, ge=10, le=600)

    # Retries
    rate_limit_retries: int = Field(default=3, ge=0, le=8)
    retry_backoff_seconds: float = Field(default=1.0, gt=0, le=30)
    retry_max_backoff_seconds: float = Field(default=12.0, gt=0, le=120)

    # Server
    host: str = "127.0.0.1"
    port: int = Field(default=8600, ge=1, le=65535)
    app_password: str | None = None
    allowed_hosts: str = ""
    data_dir: Path = PROJECT_ROOT / "data"
    max_concurrent_runs: int = Field(default=2, ge=1, le=10)
    max_runs_per_hour: int = Field(default=20, ge=1, le=1000)

    @field_validator("google_api_key", "serpapi_api_key", "app_password", mode="before")
    @classmethod
    def blank_is_missing(cls, value: object) -> str | None:
        """Treat blanks and the placeholders from .env.example as "not set"."""
        if value is None:
            return None
        text = str(value).strip()
        if not text or text.upper().startswith("YOUR_") or text.startswith("<"):
            return None
        return text

    @property
    def is_local_only(self) -> bool:
        return self.host in LOOPBACK_HOSTS

    @property
    def host_allowlist(self) -> set[str]:
        extra = {item.strip().lower() for item in self.allowed_hosts.split(",") if item.strip()}
        return LOOPBACK_HOSTS | extra


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
