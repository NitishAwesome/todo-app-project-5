"""Factory and public exports for AI provider adapters."""

from app.core.ai_config import AIConfig, AIProviderName
from app.services.ai_providers.base import (
    AIAuthError,
    AIConfigurationError,
    AIProviderError,
    AIProviderUnavailableError,
    AIRateLimitError,
    AIResponseValidationError,
    AITimeoutError,
    BaseAIProviderAdapter,
)
from app.services.ai_providers.gemini_adapter import GeminiProviderAdapter
from app.services.ai_providers.groq_adapter import GroqProviderAdapter

_ADAPTER_REGISTRY: dict[AIProviderName, type[BaseAIProviderAdapter]] = {
    "gemini": GeminiProviderAdapter,
    "groq": GroqProviderAdapter,
}


def get_ai_provider_adapter(
    config: AIConfig,
    provider: AIProviderName | None = None,
) -> BaseAIProviderAdapter:
    """Instantiate the configured AI provider adapter after validating credentials."""
    try:
        target, api_key, model = config.require_provider(provider)
    except RuntimeError as exc:
        raise AIConfigurationError(str(exc)) from None

    adapter_cls = _ADAPTER_REGISTRY.get(target)
    if adapter_cls is None:
        raise AIConfigurationError(f"Unsupported AI provider configured: {target}")
    return adapter_cls(api_key=api_key, model=model)


__all__ = [
    "AIAuthError",
    "AIConfigurationError",
    "AIProviderError",
    "AIProviderUnavailableError",
    "AIRateLimitError",
    "AIResponseValidationError",
    "AITimeoutError",
    "BaseAIProviderAdapter",
    "GeminiProviderAdapter",
    "GroqProviderAdapter",
    "get_ai_provider_adapter",
]
