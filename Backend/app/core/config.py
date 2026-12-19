"""Application configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import PostgresDsn, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]
INSECURE_SECRET_KEY = "local-development-only-change-me"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_ignore_empty=True,
        extra="ignore",
    )

    # --- Application ---
    app_env: Literal["development", "test", "staging", "production"] = "development"
    sql_echo: bool = False
    log_level: str = "INFO"
    app_secret_key: SecretStr = SecretStr(INSECURE_SECRET_KEY)
    public_app_url: str = "http://localhost:5173"
    public_api_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost,http://localhost:5173,http://127.0.0.1:5173"

    # --- Data stores ---
    database_url: PostgresDsn
    redis_url: str | None = "redis://localhost:6379/0"

    # --- Auth ---
    auth_disabled: bool = False
    auth0_domain: str | None = None
    auth0_audience: str | None = None
    auth0_claims_namespace: str = "https://acufycrm"

    # --- Messaging ---
    email_provider: Literal["stub", "resend"] = "stub"
    resend_api_key: SecretStr | None = None
    email_from: str = "onboarding@resend.dev"
    email_redirect_to: str | None = None
    sms_provider: Literal["stub", "twilio"] = "stub"
    twilio_account_sid: SecretStr | None = None
    twilio_auth_token: SecretStr | None = None
    twilio_phone_number: str | None = None
    twilio_inbound_webhook_url: str | None = None
    approval_max_age_hours: int = 24

    # --- LLM gateway ---
    llm_provider: str = "groq"
    llm_model: str = "llama-3.1-8b-instant"
    fallback_provider: str | None = None
    fallback_model: str | None = None
    llm_daily_call_limit: int = 500
    groq_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    ollama_base_url: str = "http://127.0.0.1:11434"

    # --- Observability ---
    langfuse_secret_key: SecretStr | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_base_url: str | None = None

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def _reject_unsafe_production_config(self) -> Self:
        """Fail at startup rather than run production with development shortcuts."""
        if not self.is_production:
            return self

        problems: list[str] = []
        if self.auth_disabled:
            problems.append("AUTH_DISABLED must be false")
        if not self.auth0_domain or not self.auth0_audience:
            problems.append("AUTH0_DOMAIN and AUTH0_AUDIENCE are required")
        secret = self.app_secret_key.get_secret_value()
        if secret == INSECURE_SECRET_KEY or len(secret) < 32:
            problems.append("APP_SECRET_KEY must be a unique random value of at least 32 characters")
        if urlsplit(self.public_app_url).hostname in {None, "localhost", "127.0.0.1"}:
            problems.append("PUBLIC_APP_URL must be the public address, because unsubscribe links use it")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached settings instance."""
    return Settings()
