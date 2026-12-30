from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Personal Spending Tracker Agent"
    app_env: str = "development"
    database_url: str = "postgresql+psycopg://localhost/spending_tracker"
    default_currency: str = Field(default="EUR", min_length=3, max_length=3)
    api_key: str | None = None
    llm_provider: str = "fake"
    openai_api_key: str | None = None
    openrouter_api_key: str | None = None
    openrouter_model: str = "openrouter/free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_http_referer: str = "http://localhost"
    openrouter_app_title: str = "spending-agent"
    telegram_bot_token: str | None = None
    telegram_webhook_secret: str | None = None
    telegram_allowed_chat_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    rate_limit_enabled: bool = False
    rate_limit_per_minute: int = Field(default=60, ge=1)
    # Public bookkeeping bot for freelancers (PFA): a separate Telegram bot with its own
    # token, webhook secret, route and tables. Disabled while the token is unset.
    pfa_telegram_bot_token: str | None = None
    pfa_telegram_webhook_secret: str | None = None
    pfa_storage_dir: str = "./data/pfa"
    pfa_max_file_mb: int = Field(default=10, ge=1, le=20)
    pfa_trial_days: int = Field(default=14, ge=0)
    pfa_price_stars: int = Field(default=600, ge=1)
    pfa_payment_link_url: str | None = None
    pfa_rate_limit_per_minute: int = Field(default=30, ge=1)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str] | None) -> list[str]:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return value
        return [origin.strip() for origin in value.split(",") if origin.strip()]

    @field_validator("telegram_allowed_chat_ids", mode="before")
    @classmethod
    def parse_telegram_allowed_chat_ids(cls, value: str | int | list | None) -> list[int]:
        if value is None or value == "":
            return []
        if isinstance(value, int):
            return [value]
        if isinstance(value, list):
            return [int(item) for item in value]
        return [int(item.strip()) for item in value.split(",") if item.strip()]

    @field_validator(
        "api_key",
        "openai_api_key",
        "openrouter_api_key",
        "telegram_bot_token",
        "telegram_webhook_secret",
        "pfa_telegram_bot_token",
        "pfa_telegram_webhook_secret",
        "pfa_payment_link_url",
        mode="before",
    )
    @classmethod
    def blank_strings_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @model_validator(mode="after")
    def require_production_secrets(self) -> "Settings":
        """Fail closed: a production deploy must not start with open endpoints."""
        if not self.is_production:
            return self
        missing: list[str] = []
        if not self.api_key:
            missing.append("API_KEY")
        if self.telegram_bot_token:
            if not self.telegram_webhook_secret:
                missing.append("TELEGRAM_WEBHOOK_SECRET")
            if not self.telegram_allowed_chat_ids:
                missing.append("TELEGRAM_ALLOWED_CHAT_IDS")
        if self.pfa_telegram_bot_token and not self.pfa_telegram_webhook_secret:
            missing.append("PFA_TELEGRAM_WEBHOOK_SECRET")
        if missing:
            raise ValueError(f"Missing required production settings: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
