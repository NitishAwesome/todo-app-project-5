"""Google Gemini REST API adapter for AI Smart Task Prioritizer."""

from app.services.ai_providers.base import (
    AIResponseValidationError,
    BaseAIProviderAdapter,
    post_json_with_handling,
)


class GeminiProviderAdapter(BaseAIProviderAdapter):
    """Calls Google Gemini `generateContent` endpoint using `x-goog-api-key` header."""

    provider_name = "gemini"

    def generate_json_text(self, prompt: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
            },
        }
        data = post_json_with_handling(
            provider_label="Google Gemini API",
            url=url,
            headers={"x-goog-api-key": self.api_key},
            payload=payload,
            timeout_sec=self.timeout_sec,
        )

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise AIResponseValidationError(
                "Google Gemini API returned no prioritization candidates."
            )

        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(
            p.get("text", "") for p in parts if isinstance(p, dict)
        ).strip()
        if not text:
            raise AIResponseValidationError(
                "Google Gemini API returned an empty response payload."
            )
        return text
