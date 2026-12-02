"""Groq REST API adapter for AI Smart Task Prioritizer."""

from app.services.ai_providers.base import (
    AIResponseValidationError,
    BaseAIProviderAdapter,
    post_json_with_handling,
)


class GroqProviderAdapter(BaseAIProviderAdapter):
    """Calls Groq OpenAI-compatible `/chat/completions` endpoint."""

    provider_name = "groq"

    def generate_json_text(self, prompt: str) -> str:
        url = "https://api.groq.com/openai/v1/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are Planova's task prioritization engine. Always reply with strictly valid JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            # Generous completion budget so reasoning models finish emitting JSON content
            "max_completion_tokens": 4096,
        }
        data = post_json_with_handling(
            provider_label="Groq API",
            url=url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload=payload,
            timeout_sec=self.timeout_sec,
        )

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIResponseValidationError(
                "Groq API returned no prioritization choices."
            )

        content = choices[0].get("message", {}).get("content")
        text = content.strip() if isinstance(content, str) else ""
        if not text:
            raise AIResponseValidationError(
                "Groq API returned an empty response payload."
            )
        return text
