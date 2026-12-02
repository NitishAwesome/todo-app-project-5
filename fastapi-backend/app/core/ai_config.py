"""
Safe AI Provider Configuration & Validation for Planova.

Loads Google Gemini and Groq configuration from `fastapi-backend/.env`
without exposing API keys in logs, exceptions, or serialized status payloads.
"""

import os
from functools import lru_cache
from typing import Literal
from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr, field_validator

AIProviderName = Literal["gemini", "groq"]

_PLACEHOLDER_MARKERS = (
    "your_gemini_api_key_here",
    "your_groq_api_key_here",
    "changeme",
    "replace_me",
)


def _load_backend_env() -> None:
    """Load environment variables from fastapi-backend/.env if present."""
    env_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "../../.env")
    )
    if os.path.exists(env_path):
        load_dotenv(env_path, override=False)
    else:
        load_dotenv(override=False)


def _clean_env(name: str, default: str = "") -> str:
    """Read an environment variable trimmed of surrounding whitespace."""
    raw = os.getenv(name)
    return raw.strip() if raw is not None else default


def _is_valid_secret(value: SecretStr | None) -> bool:
    """Check whether a SecretStr contains a non-empty, non-placeholder key."""
    if value is None:
        return False
    raw = value.get_secret_value().strip()
    if not raw or len(raw) < 10:
        return False
    return raw.lower() not in _PLACEHOLDER_MARKERS


class AIConfig(BaseModel):
    """Validated AI provider configuration backed by Pydantic SecretStr."""

    default_provider: AIProviderName = Field(default="gemini")
    gemini_api_key: SecretStr | None = Field(default=None)
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    groq_api_key: SecretStr | None = Field(default=None)
    groq_model: str = Field(default="openai/gpt-oss-20b", min_length=1)

    @field_validator("default_provider", mode="before")
    @classmethod
    def normalize_provider(cls, value: object) -> str:
        """Normalize provider names to lowercase before Literal validation."""
        if isinstance(value, str):
            return value.strip().lower()
        return str(value)

    @field_validator("gemini_model", "groq_model", mode="before")
    @classmethod
    def strip_model_name(cls, value: object) -> str:
        """Strip whitespace from configured model IDs."""
        return value.strip() if isinstance(value, str) else str(value)

    def is_provider_configured(self, provider: AIProviderName) -> bool:
        """Return True if the selected provider has a non-placeholder API key and model."""
        if provider == "gemini":
            return _is_valid_secret(self.gemini_api_key) and bool(self.gemini_model)
        return _is_valid_secret(self.groq_api_key) and bool(self.groq_model)

    def require_provider(self, provider: AIProviderName | None = None) -> tuple[AIProviderName, str, str]:
        """Validate and return `(provider, api_key, model)` without exposing secrets on error."""
        target: AIProviderName = provider or self.default_provider
        if target == "gemini":
            if not _is_valid_secret(self.gemini_api_key):
                raise RuntimeError(
                    "GEMINI_API_KEY is missing or uses a placeholder value in fastapi-backend/.env."
                )
            if not self.gemini_model:
                raise RuntimeError("GEMINI_MODEL is missing or empty in fastapi-backend/.env.")
            assert self.gemini_api_key is not None
            return target, self.gemini_api_key.get_secret_value().strip(), self.gemini_model

        if not _is_valid_secret(self.groq_api_key):
            raise RuntimeError(
                "GROQ_API_KEY is missing or uses a placeholder value in fastapi-backend/.env."
            )
        if not self.groq_model:
            raise RuntimeError("GROQ_MODEL is missing or empty in fastapi-backend/.env.")
        assert self.groq_api_key is not None
        return target, self.groq_api_key.get_secret_value().strip(), self.groq_model

    def get_safe_summary(self) -> dict[str, str | bool]:
        """Return non-sensitive configuration status suitable for logs and health checks."""
        return {
            "default_provider": self.default_provider,
            "gemini_configured": self.is_provider_configured("gemini"),
            "gemini_model": self.gemini_model,
            "groq_configured": self.is_provider_configured("groq"),
            "groq_model": self.groq_model,
        }


@lru_cache(maxsize=1)
def get_ai_config() -> AIConfig:
    """Load, validate, and cache AI provider configuration from environment."""
    _load_backend_env()

    gemini_raw = _clean_env("GEMINI_API_KEY")
    groq_raw = _clean_env("GROQ_API_KEY")

    return AIConfig(
        default_provider=_clean_env("AI_DEFAULT_PROVIDER", "gemini") or "gemini",
        gemini_api_key=SecretStr(gemini_raw) if gemini_raw else None,
        gemini_model=_clean_env("GEMINI_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite",
        groq_api_key=SecretStr(groq_raw) if groq_raw else None,
        groq_model=_clean_env("GROQ_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
    )


def validate_ai_config(require_both: bool = False) -> dict[str, str | bool]:
    """Validate default provider (or both providers when `require_both=True`)."""
    config = get_ai_config()
    if require_both:
        config.require_provider("gemini")
        config.require_provider("groq")
    else:
        config.require_provider(config.default_provider)
    return config.get_safe_summary()
