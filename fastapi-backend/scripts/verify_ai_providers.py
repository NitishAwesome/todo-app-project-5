"""
Independent Verification Script for Planova AI Providers (Google Gemini & Groq).

Validates configuration from fastapi-backend/.env using `app.core.ai_config`,
verifies model availability against each provider's live `/models` endpoint,
and sends a minimal test prompt to both providers independently.

Never prints or logs API keys.
"""

import json
import os
import ssl
import sys
import urllib.error
import urllib.request
import certifi

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.ai_config import get_ai_config, validate_ai_config

SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def _http_json(url: str, headers: dict[str, str], payload: dict | None = None) -> tuple[int, dict]:
    """Execute an HTTPS JSON request and return `(status_code, parsed_json)`."""
    req_headers = {"User-Agent": "Planova-Backend/2.0", **headers}
    data = None
    method = "GET"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
        method = "POST"

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=20, context=SSL_CONTEXT) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_gemini(api_key: str, model: str) -> None:
    """Verify Gemini model availability and `generateContent` endpoint."""
    st_list, list_data = _http_json(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
        headers={"x-goog-api-key": api_key},
    )
    available = {
        m["name"].replace("models/", "")
        for m in list_data.get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
    }
    if model not in available:
        raise RuntimeError(f"Configured Gemini model '{model}' not found in available models list.")

    st_gen, gen_data = _http_json(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key},
        payload={
            "contents": [
                {"parts": [{"text": "Reply with exactly: Planova Gemini OK"}]}
            ],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 64},
        },
    )
    candidates = gen_data.get("candidates", [])
    reply = ""
    if candidates:
        parts = candidates[0].get("content", {}).get("parts", [])
        reply = "".join(p.get("text", "") for p in parts).strip()

    print(
        f"[PASS] Gemini API -> models={st_list} ({len(available)} models), "
        f"generateContent={st_gen}, model={model}, reply={reply!r}"
    )


def test_groq(api_key: str, model: str) -> None:
    """Verify Groq model availability and `/chat/completions` endpoint."""
    st_list, list_data = _http_json(
        "https://api.groq.com/openai/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
    )
    available = {m["id"] for m in list_data.get("data", [])}
    if model not in available:
        raise RuntimeError(f"Configured Groq model '{model}' not found in available models list.")

    st_chat, chat_data = _http_json(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        payload={
            "model": model,
            "messages": [
                {"role": "user", "content": "Reply with exactly: Planova Groq OK"}
            ],
            "temperature": 0,
            "max_completion_tokens": 256,
        },
    )
    choices = chat_data.get("choices", [])
    reply = choices[0].get("message", {}).get("content", "").strip() if choices else ""

    print(
        f"[PASS] Groq API   -> models={st_list} ({len(available)} models), "
        f"chat/completions={st_chat}, model={model}, reply={reply!r}"
    )


def main() -> int:
    print("=== PLANOVA AI PROVIDER CONFIGURATION & CONNECTION CHECK ===")
    try:
        summary = validate_ai_config(require_both=True)
        print("Safe Config Summary:", json.dumps(summary))
        config = get_ai_config()
    except Exception as exc:
        print(f"[FAIL] Config validation failed: {exc}")
        return 1

    failures = 0
    for name, tester in (("gemini", test_gemini), ("groq", test_groq)):
        try:
            _, key, model = config.require_provider(name)
            tester(key, model)
        except urllib.error.HTTPError as exc:
            err_raw = exc.read().decode("utf-8", errors="replace")[:300]
            print(f"[FAIL] {name.title()} HTTP {exc.code}: {err_raw}")
            failures += 1
        except Exception as exc:
            print(f"[FAIL] {name.title()} Error: {type(exc).__name__}: {exc}")
            failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
