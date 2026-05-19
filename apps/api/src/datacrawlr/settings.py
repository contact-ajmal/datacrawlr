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
    # Default provider is OpenRouter's free tier — no credit card, no
    # surprise spend. Anthropic + OpenAI stay available as paid
    # alternatives when the free-tier rate limits (20/min, 200/day)
    # aren't enough.
    llm_provider: Literal["none", "openrouter", "anthropic", "openai", "local"] = (
        "openrouter"
    )
    llm_model: str = Field(
        default="openrouter/auto",
        description=(
            "Model identifier passed to whichever provider SDK is "
            "active. Defaults to OpenRouter's free auto-router."
        ),
    )
    llm_max_tokens: int = Field(default=600, ge=16, le=8000)
    llm_timeout_seconds: float = Field(default=60.0, ge=1.0, le=600.0)

    # OpenRouter — sign up at https://openrouter.ai/keys
    openrouter_api_key: str = Field(default="")
    openrouter_base_url: str = Field(default="https://openrouter.ai/api/v1")
    openrouter_app_name: str = Field(default="Datacrawlr")
    openrouter_app_url: str = Field(default="https://datacrawlr.com")

    # Free-only auto routing. When ``LLM_MODEL=openrouter/auto:free``
    # the client sends OpenRouter the comma-separated chain below as
    # the ``models`` fallback list — OpenRouter picks the first model
    # that's currently live and within the user's free quota. Pin a
    # specific ``:free`` model in LLM_MODEL when you'd rather not
    # surprise yourself with a route change.
    openrouter_free_fallback_models: str = Field(
        default=(
            "deepseek/deepseek-chat-v3.1:free,"
            "meta-llama/llama-3.3-70b-instruct:free,"
            "qwen/qwen3-235b-a22b:free,"
            "google/gemini-2.0-flash-exp:free,"
            "mistralai/mistral-small-3.2-24b-instruct:free"
        ),
        description=(
            "Comma-separated OpenRouter model ids used as the free-only "
            "fallback chain when LLM_MODEL=openrouter/auto:free."
        ),
    )

    # Paid alternatives.
    anthropic_api_key: str = Field(default="")
    anthropic_model: str = Field(default="claude-haiku-4-5-20251001")
    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-4o-mini")

    # Free-tier safety nets. OpenRouter free quota = 20 req/min and
    # 200 req/day per account; we stay a few requests under each so a
    # bursty CLI session doesn't accidentally trip the upstream limit.
    llm_daily_request_budget: int = Field(default=180, ge=1)
    llm_per_minute_budget: int = Field(default=18, ge=1)
    llm_daily_budget_usd: float = Field(
        default=5.00,
        ge=0.0,
        description=(
            "Hard USD ceiling for paid providers (Anthropic / OpenAI). "
            "Independent of the request-count budgets above; both gates "
            "must pass before an paid LLM call goes out."
        ),
    )

    @field_validator("openrouter_api_key", "anthropic_api_key", "openai_api_key")
    @classmethod
    def _strip_key_whitespace(cls, value: str) -> str:
        # Copy-paste from a 1Password vault often picks up trailing
        # whitespace; strip silently so the user doesn't get a 401
        # they can't see in their .env.
        return value.strip() if isinstance(value, str) else value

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
