from functools import lru_cache
import random
import time
from typing import Callable, TypeVar

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

T = TypeVar("T")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_api_key: str | None = None
    serpapi_api_key: str | None = None
    gemini_model_id: str = "gemini-3.5-flash-lite"
    request_timeout_seconds: int = Field(default=15, ge=1, le=120)
    rate_limit_retries: int = Field(default=3, ge=0, le=8)
    retry_backoff_seconds: float = Field(default=1.0, gt=0, le=30)
    retry_max_backoff_seconds: float = Field(default=12.0, gt=0, le=120)
    max_search_results: int = Field(default=8, ge=1, le=25)

    @field_validator("google_api_key", "serpapi_api_key", mode="before")
    @classmethod
    def normalize_api_key(cls, value: object) -> str | None:
        if value is None:
            return None
        key = str(value).strip()
        if not key or key.upper().startswith("YOUR_") or key.startswith("<"):
            return None
        return key

    def create_gemini_model(self):
        if not self.google_api_key:
            raise RuntimeError("Set GOOGLE_API_KEY before creating a Gemini model.")
        from agno.models.google import Gemini

        return Gemini(id=self.gemini_model_id, api_key=self.google_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def _status_code(error: Exception) -> int | None:
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(getattr(error, "response", None), "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def with_rate_limit_retry(
    operation: Callable[[], T],
    settings: Settings,
    *,
    sleep: Callable[[float], None] = time.sleep,
    jitter: Callable[[], float] = random.random,
) -> T:
    retryable_statuses = {429, 500, 502, 503, 504}
    for attempt in range(settings.rate_limit_retries + 1):
        try:
            return operation()
        except Exception as error:
            if _status_code(error) not in retryable_statuses or attempt >= settings.rate_limit_retries:
                raise
            delay = min(
                settings.retry_max_backoff_seconds,
                settings.retry_backoff_seconds * (2**attempt),
            )
            sleep(delay + jitter() * min(delay * 0.1, 1.0))
    raise RuntimeError("Retry loop exited unexpectedly.")
