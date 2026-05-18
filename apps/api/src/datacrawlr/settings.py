"""Application settings loaded from the environment.

Resolution order, top-down:
    1. Real environment variables (set in shell, Docker, or systemd).
    2. ``apps/api/.env.local`` — developer's local overrides (gitignored).
    3. ``apps/api/.env`` — committed defaults if present.

``.env.example`` is documentation only; it is never read at runtime.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, HttpUrl, RedisDsn, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_API_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_API_DIR / ".env", _API_DIR / ".env.local"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Database ----------------------------------------------------------
    database_url: str = Field(
        default="postgresql+asyncpg://datacrawlr:datacrawlr@localhost:5432/datacrawlr",
        description="SQLAlchemy async URL. Must use the asyncpg driver.",
    )

    # --- Redis -------------------------------------------------------------
    redis_url: RedisDsn = Field(default=RedisDsn("redis://localhost:6379/0"))

    # --- OpenSearch --------------------------------------------------------
    opensearch_url: HttpUrl = Field(default=HttpUrl("http://localhost:9200"))
    opensearch_username: str = Field(default="admin")
    opensearch_password: str = Field(default="")

    # --- Source API credentials (all optional) -----------------------------
    huggingface_token: str = Field(default="")
    github_token: str = Field(default="")
    kaggle_api_token: str = Field(default="")
    kaggle_username: str = Field(default="")
    kaggle_key: str = Field(default="")

    # --- Application -------------------------------------------------------
    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    user_agent: str = "Datacrawlr/0.1 (+https://datacrawlr.com/bot)"

    # --- Crawl politeness --------------------------------------------------
    default_rate_limit_rps: float = 2.0
    default_timeout_seconds: float = 30.0

    # --- LLM enrichment ----------------------------------------------------
    # ``none`` (default) keeps AI summary generation off so the stack runs
    # without API keys. Flip to ``anthropic`` or ``openai`` once the keys
    # are in ``.env.local``.
    llm_provider: Literal["none", "anthropic", "openai", "local"] = "none"
    anthropic_api_key: str = Field(default="")
    openai_api_key: str = Field(default="")
    llm_model: str = Field(
        default="claude-haiku-4-5-20251001",
        description=(
            "Model identifier passed straight to the provider SDK. "
            "Defaults match Anthropic; switch when LLM_PROVIDER=openai."
        ),
    )
    llm_daily_budget_usd: float = Field(
        default=5.00,
        ge=0.0,
        description=(
            "Soft cap on LLM spend per UTC day. The enricher skips work "
            "(rather than throwing) once consumed_today >= limit."
        ),
    )

    # --- Admin auth --------------------------------------------------------
    # When empty, the entire /admin sub-tree is disabled (every request gets
    # 403). Generate a strong value with `python -c "import secrets;
    # print(secrets.token_urlsafe(32))"` and set it in `.env.local`.
    admin_api_key: str = Field(
        default="",
        description="Required value of the X-Admin-Key header on /admin endpoints.",
    )

    # --- Ops alerting ------------------------------------------------------
    # Slack / Discord / generic JSON webhook URL. When set, the health
    # evaluator POSTs structured alerts on source status transitions
    # (active → degraded → failing). Empty disables alerting; failures
    # to deliver are logged and never block the crawl.
    ops_webhook_url: str = Field(
        default="",
        description="POST endpoint for source-health alerts. Empty = log only.",
    )

    # --- CORS --------------------------------------------------------------
    # ``NoDecode`` keeps pydantic-settings from JSON-parsing the env value;
    # the validator below splits a plain comma-separated string instead.
    frontend_urls: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        description="Comma-separated list of allowed frontend origins.",
    )

    @field_validator("frontend_urls", mode="before")
    @classmethod
    def _split_csv(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _require_asyncpg(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the asyncpg driver "
                "(postgresql+asyncpg://...). Got: " + value.split("://", 1)[0] + "://"
            )
        return value

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
