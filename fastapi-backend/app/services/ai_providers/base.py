"""Base abstractions, shared HTTPS helper, and error mapping for AI adapters."""

import json
import re
import ssl
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
import certifi

SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


class AIProviderError(Exception):
    """Base error for AI provider integration failures."""

    status_code: int = 502

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class AIConfigurationError(AIProviderError):
    """Raised when required provider settings are missing or invalid."""

    status_code = 503


class AIAuthError(AIProviderError):
    """Raised when a provider rejects an API key or credentials."""

    status_code = 502


class AIRateLimitError(AIProviderError):
    """Raised when a provider returns HTTP 429 rate-limit responses."""

    status_code = 429

    def __init__(self, message: str, retry_after_sec: float | None = None):
        super().__init__(message, status_code=429)
        self.retry_after_sec = retry_after_sec


class AITimeoutError(AIProviderError):
    """Raised when a provider call exceeds the network timeout."""

    status_code = 504


class AIProviderUnavailableError(AIProviderError):
    """Raised when a provider cannot be reached or returns 5xx errors."""

    status_code = 503


class AIResponseValidationError(AIProviderError):
    """Raised when a provider returns malformed or invalid JSON output."""

    status_code = 502


def post_json_with_handling(
    provider_label: str,
    url: str,
    headers: dict[str, str],
    payload: dict,
    timeout_sec: float = 30.0,
) -> dict:
    """Execute an HTTPS JSON POST request and translate errors into safe domain exceptions."""
    req_headers = {
        "Content-Type": "application/json",
        "User-Agent": "Planova-Backend/2.0",
        "Connection": "close",
        **headers,
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout_sec, context=SSL_CONTEXT) as resp:
            raw_text = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw_text)
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="replace")
        err_lower = err_text.lower()

        if exc.code in (401, 403) or (
            exc.code == 400 and ("api key" in err_lower or "api_key_invalid" in err_lower)
        ):
            raise AIAuthError(
                f"{provider_label} rejected the configured API key. Please check your backend .env settings."
            ) from None
        if exc.code == 429:
            retry_after_sec: float | None = None
            raw_retry = (
                (exc.headers.get("Retry-After") or exc.headers.get("x-ratelimit-reset-tokens"))
                if exc.headers
                else None
            )
            if raw_retry:
                cleaned = raw_retry.strip().lower().rstrip("s")
                try:
                    retry_after_sec = max(0.0, float(cleaned))
                except ValueError:
                    retry_after_sec = None
            if retry_after_sec is None:
                m = re.search(r"try again in\s+([0-9]+(?:\.[0-9]+)?)s", err_lower)
                if m:
                    retry_after_sec = max(0.0, float(m.group(1)))
            raise AIRateLimitError(
                f"{provider_label} rate limit reached. Please wait a moment and try again.",
                retry_after_sec=retry_after_sec,
            ) from None
        if exc.code >= 500:
            raise AIProviderUnavailableError(
                f"{provider_label} is temporarily unavailable (HTTP {exc.code})."
            ) from None
        raise AIProviderError(
            f"{provider_label} request failed (HTTP {exc.code}).",
            status_code=502,
        ) from None
    except TimeoutError:
        raise AITimeoutError(
            f"{provider_label} request timed out after {int(timeout_sec)}s."
        ) from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise AITimeoutError(
                f"{provider_label} connection timed out."
            ) from None
        raise AIProviderUnavailableError(
            f"Unable to reach {provider_label}. Please check network connectivity or try again later."
        ) from None
    except json.JSONDecodeError:
        raise AIResponseValidationError(
            f"{provider_label} returned an invalid HTTP JSON envelope."
        ) from None


class BaseAIProviderAdapter(ABC):
    """Abstract adapter interface implemented by each AI backend provider."""

    provider_name: str

    def __init__(self, api_key: str, model: str, timeout_sec: float = 30.0):
        self.api_key = api_key
        self.model = model
        self.timeout_sec = timeout_sec

    @abstractmethod
    def generate_json_text(self, prompt: str) -> str:
        """Send prompt to provider and return raw text intended to parse as JSON."""
