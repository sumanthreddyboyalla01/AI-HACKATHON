"""Application settings loaded strictly from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FORBIDDEN_SECRET_SUBSTRINGS = (
    "replace_with",
    "change_me",
    "your_",
    "secret_key_here",
    "example",
)


class Settings(BaseSettings):
    """Fail-fast configuration with zero hardcoded production secrets."""

    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "testing", "production"] = "development"
    app_name: str = "Twiggy Genie"
    app_version: str = "0.1.0"
    debug: bool = False

    # Required — no hardcoded default credentials
    database_url: str = Field(..., min_length=12)
    test_database_url: str | None = None

    # Required — no hardcoded default secret
    jwt_secret_key: str = Field(..., min_length=32)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=30, ge=1, le=240)
    jwt_refresh_token_expire_days: int = Field(default=7, ge=1, le=30)
    jwt_eval_token_expire_minutes: int = Field(default=120, ge=5, le=1440)

    cors_origins: str = "http://localhost:3000"
    trusted_proxy_ips: str = ""
    mcp_allowed_hosts: str = "127.0.0.1:*,localhost:*"
    mcp_allowed_origins: str = "http://127.0.0.1:3000,http://localhost:3000"

    # Zero disables the corresponding daily UTC admission check.
    chat_daily_user_tokens: int = Field(default=0, ge=0)
    chat_daily_cost_cents: int = Field(default=0, ge=0)
    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = Field(default=20, ge=1, le=1000)
    rate_limit_eval_per_minute: int = Field(default=120, ge=1, le=5000)
    rate_limit_chat_per_minute: int = Field(default=30, ge=1, le=600)

    # LLM config (Groq default, Gemini configurable fallback)
    default_llm_provider: Literal["groq", "gemini"] = "groq"
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_input_price_per_1m_usd: float = Field(default=0.33, ge=0.0)
    groq_output_price_per_1m_usd: float = Field(default=0.71, ge=0.0)

    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_input_price_per_1m_usd: float = Field(default=0.30, ge=0.0)
    gemini_output_price_per_1m_usd: float = Field(default=2.50, ge=0.0)

    # Agent reliability & MCP client controls
    llm_timeout_seconds: float = Field(default=25.0, gt=1.0, le=120.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    agent_max_tool_calls_per_turn: int = Field(default=8, ge=1, le=20)
    agent_max_turn_seconds: float = Field(default=45.0, gt=2.0, le=180.0)
    agent_max_history_messages: int = Field(default=16, ge=4, le=60)
    mcp_internal_url: str = "http://127.0.0.1:8000/mcp"

    # Simulated order lifecycle & delivery ETA parameters (documented in ARCHITECTURE.md)
    simulated_travel_speed_kmh: float = Field(default=20.0, gt=1.0, le=120.0)
    simulated_road_factor: float = Field(default=1.30, ge=1.0, le=3.0)
    simulated_min_travel_minutes: int = Field(default=5, ge=0, le=60)
    order_sim_step_seconds: int = Field(default=15, ge=1, le=3600)
    order_sim_enabled: bool = True
    confirmation_ttl_seconds: int = Field(default=300, ge=10, le=1800)
    big_order_threshold_paise: int = Field(default=200_000, gt=0)
    sse_heartbeat_seconds: int = Field(default=15, ge=1, le=120)

    dataset_dir: str = "data/raw/twiggy_genie_v1/twiggy_genie_v1"

    @field_validator("jwt_secret_key")
    @classmethod
    def reject_placeholder_secret(cls, value: str) -> str:
        lower = value.lower()
        if any(marker in lower for marker in _FORBIDDEN_SECRET_SUBSTRINGS):
            raise ValueError(
                "JWT_SECRET_KEY contains a placeholder value; generate a real random secret."
            )
        return value

    @field_validator("database_url")
    @classmethod
    def require_postgres_asyncpg(cls, value: str) -> str:
        if not value.startswith(("postgresql+asyncpg://", "postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must be a PostgreSQL connection URL.")
        return value

    @model_validator(mode="after")
    def enforce_production_safety(self) -> "Settings":
        """Fail fast on unsafe configurations when APP_ENV=production."""
        if self.app_env != "production":
            return self
        if self.debug:
            raise ValueError("DEBUG must be false when APP_ENV=production.")
        if not self.rate_limit_enabled:
            raise ValueError("RATE_LIMIT_ENABLED must be true when APP_ENV=production.")
        for origin in self.cors_origin_list:
            if "*" in origin:
                raise ValueError("Wildcard CORS_ORIGINS are forbidden in production.")
            if not origin.startswith("https://"):
                raise ValueError(f"CORS origin '{origin}' must use https:// in production.")
        for origin in self.mcp_allowed_origin_list:
            if not origin.startswith("https://"):
                raise ValueError(f"MCP allowed origin '{origin}' must use https:// in production.")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def trusted_proxy_ip_set(self) -> set[str]:
        return {item.strip() for item in self.trusted_proxy_ips.split(",") if item.strip()}

    @property
    def mcp_allowed_host_list(self) -> list[str]:
        return [item.strip() for item in self.mcp_allowed_hosts.split(",") if item.strip()]

    @property
    def mcp_allowed_origin_list(self) -> list[str]:
        return [item.strip() for item in self.mcp_allowed_origins.split(",") if item.strip()]

    @property
    def resolved_dataset_dir(self) -> Path:
        path = Path(self.dataset_dir)
        return path if path.is_absolute() else (_REPO_ROOT / path).resolve()

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
