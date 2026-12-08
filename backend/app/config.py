"""Single source of truth for configuration.

Every tunable in Attest is read from here. There are no bare ``os.getenv`` calls
elsewhere in the codebase — that is enforced by a test in
``app/tests/unit/test_config_discipline.py``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ── Core ────────────────────────────────────────────────────────────────
    APP_ENV: Literal["development", "test", "production"] = "development"
    APP_VERSION: str = "0.1.0"
    SECRET_KEY: str = "change-me"
    API_BASE_URL: str = "http://localhost:8000"
    CORS_ORIGINS: str = "http://localhost:5173"

    # ── Database ────────────────────────────────────────────────────────────
    DATABASE_URL: str = "postgresql+psycopg://attest:attest@postgres:5432/attest"

    # ── Queue ───────────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://redis:6379/0"
    # "redis" runs jobs on the RQ worker; "inline" runs them in-process, which is
    # what `make seed`, the eval harness and the test-suite use.
    QUEUE_BACKEND: Literal["redis", "inline"] = "redis"

    # ── Storage ─────────────────────────────────────────────────────────────
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    STORAGE_LOCAL_PATH: str = "/data/documents"
    S3_BUCKET: str = ""
    S3_ENDPOINT_URL: str = ""
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_REGION: str = "us-east-1"

    # ── LLM ─────────────────────────────────────────────────────────────────
    # "mock" replays recorded fixtures — used by tests and by anyone running the
    # stack without an API key.
    LLM_PROVIDER: Literal["anthropic", "openai", "gemini", "mock"] = "anthropic"
    LLM_API_KEY: str = ""
    # Sonnet tier for extraction: this is a high-volume per-document call where
    # the hard part is layout comprehension, and Sonnet 5 is at or near Opus on
    # vision-grounded transcription for a third of the cost. Haiku classifies,
    # because that call returns one word from a closed set.
    LLM_EXTRACTION_MODEL: str = "claude-sonnet-5"
    LLM_CLASSIFY_MODEL: str = "claude-haiku-4-5"
    LLM_MAX_RETRIES: int = 3
    LLM_TIMEOUT_SECONDS: int = 120
    LLM_MAX_OUTPUT_TOKENS: int = 16000
    LLM_MOCK_FIXTURE_DIR: str = ""

    # Per-million-token prices, used only to report cost in the eval harness.
    LLM_INPUT_COST_PER_MTOK: float = 3.0
    LLM_OUTPUT_COST_PER_MTOK: float = 15.0

    # ── Pipeline tuning ─────────────────────────────────────────────────────
    CONFIDENCE_REVIEW_THRESHOLD: float = 0.85
    AMOUNT_TOLERANCE: float = 0.02
    MAX_UPLOAD_MB: int = 25
    MAX_PAGES_PER_DOC: int = 20
    OCR_DPI: int = 300
    # Page images are rendered at a lower DPI than OCR — the review pane never
    # needs 300dpi and the payload cost is real.
    RENDER_DPI: int = 150
    GROUNDING_FUZZ_CUTOFF: int = 88
    SCANNED_TEXT_THRESHOLD: int = 100
    ANOMALY_MIN_HISTORY: int = 5
    ANOMALY_SIGMA: float = 3.0
    NEAR_DUPLICATE_DAYS: int = 3

    # ── Auth ────────────────────────────────────────────────────────────────
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 60
    REFRESH_TOKEN_DAYS: int = 14

    @field_validator("CONFIDENCE_REVIEW_THRESHOLD")
    @classmethod
    def _threshold_in_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("CONFIDENCE_REVIEW_THRESHOLD must be between 0 and 1")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        """Explicit origins only. A wildcard here would defeat the cookie-less
        bearer-token design the moment anyone adds credentialed requests."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings: Settings = get_settings()


def reload_settings() -> Settings:
    """Used by tests that manipulate the environment."""
    global settings
    get_settings.cache_clear()
    settings = get_settings()
    return settings


__all__ = ["Settings", "settings", "get_settings", "reload_settings", "Field"]
