"""Provider-neutral JSON-schema generation with local validation and repair."""

import os
import re
from collections.abc import Callable
from threading import Lock
from time import monotonic, sleep
from typing import Any, TypeVar

import requests
from pydantic import BaseModel, ValidationError

from app import config  # Loads the project's .env before reading provider settings.

Schema = dict[str, Any]
T = TypeVar("T", bound=BaseModel)
Generate = Callable[[str, str, str, Schema], str]
_pace_lock = Lock()
_last_call: dict[str, float] = {}


class LLMError(RuntimeError):
    """A provider or schema failure safe to report in the UI."""


class LLM:
    def __init__(self, generate: Generate) -> None:
        self.generate = generate

    def structured(self, schema: type[T], instructions: str, data: str, *,
                   check: Callable[[T], None] | None = None) -> T:
        """Validate every response, removing JSON fences and retrying one invalid answer."""
        wire_schema = schema.model_json_schema()
        repair = ""
        for _ in range(2):
            generated = self.generate(instructions + repair, data, schema.__name__, wire_schema)
            raw = generated.strip() if isinstance(generated, str) else ""
            fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.DOTALL | re.IGNORECASE)
            if fenced:
                raw = fenced.group(1)
            try:
                result = schema.model_validate_json(raw, strict=True)
                if check is not None:
                    check(result)
                return result
            except ValidationError as error:
                problems = [
                    f"{'.'.join(map(str, item['loc'])) or 'JSON root'}: {item['type']}"
                    for item in error.errors(include_input=False)[:5]
                ]
                repair = "\nReturn a fresh JSON object. Fix these errors: " + "; ".join(problems)
            except ValueError as error:
                repair = f"\nReturn a fresh JSON object. {error}"
        raise LLMError("The configured model did not return valid schema-conforming JSON after a retry.")


def _post(provider: str, url: str, body: Schema, headers: dict[str, str] | None = None) -> Schema:
    if provider != "ollama":
        try:
            interval = min(60, max(1, float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "12"))))
        except ValueError as error:
            raise LLMError("LLM_MIN_INTERVAL_SECONDS must be a number.") from error
        with _pace_lock:
            sleep(max(0, interval - (monotonic() - _last_call.get(provider, 0))))
            _last_call[provider] = monotonic()
    try:
        with requests.Session() as session:
            if provider == "ollama":
                session.trust_env = False
            with session.post(url, json=body, headers=headers, timeout=(5, 90), allow_redirects=False) as response:
                if response.status_code != 200:
                    hint = " Check the configured API key, model and free-tier quota (or pull the Ollama model)."
                    raise LLMError(f"{provider} returned HTTP {response.status_code}.{hint}")
                return response.json()
    except (requests.RequestException, ValueError) as error:
        raise LLMError(f"{provider} did not return a valid HTTP response. Check the provider settings.") from error


def from_env() -> LLM:
    """Select a schema-capable backend without changing application logic."""
    provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
    defaults = {"ollama": "qwen2.5:3b", "groq": "openai/gpt-oss-20b", "gemini": "gemini-3.1-flash-lite"}
    if provider not in defaults:
        raise LLMError("Set LLM_PROVIDER to ollama, groq or gemini.")
    model = os.getenv("LLM_MODEL", "").strip() or defaults[provider]
    api_key = os.getenv(f"{provider.upper()}_API_KEY", "").strip()
    if provider != "ollama" and not api_key:
        raise LLMError(f"Set {provider.upper()}_API_KEY to use {provider}.")
    if provider == "gemini" and not re.fullmatch(r"[\w.-]+", model):
        raise LLMError("Use a bare Gemini model ID for LLM_MODEL.")

    def generate(instructions: str, data: str, name: str, schema: Schema) -> str:
        messages = [{"role": "system", "content": instructions}, {"role": "user", "content": data}]
        try:
            if provider == "ollama":
                base = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
                if ":cloud" in model or "-cloud" in model:
                    raise LLMError("Choose an Ollama model that runs locally and supports structured outputs.")
                try:
                    context_size = max(4096, min(32768, int(os.getenv("OLLAMA_CONTEXT_SIZE", "16384"))))
                except ValueError as error:
                    raise LLMError("OLLAMA_CONTEXT_SIZE must be an integer.") from error
                output_tokens = {"NextQuestion": 180, "SearchPlan": 420, "ExtractedProfile": 900}.get(name, 2000)
                result = _post(provider, f"{base}/api/chat", {
                    "model": model, "messages": messages, "stream": False, "format": schema,
                    "options": {"temperature": 0, "num_ctx": context_size, "num_predict": output_tokens},
                })
                return result["message"]["content"]
            if provider == "groq":
                result = _post(provider, "https://api.groq.com/openai/v1/chat/completions", {
                    "model": model, "messages": messages, "max_completion_tokens": 4096,
                    "response_format": {"type": "json_schema", "json_schema": {
                        "name": name, "strict": True, "schema": schema,
                    }},
                }, {"Authorization": f"Bearer {api_key}"})
                return result["choices"][0]["message"]["content"] or ""

            result = _post(provider, f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {
                "systemInstruction": {"parts": [{"text": instructions}]},
                "contents": [{"parts": [{"text": data}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema},
            }, {"x-goog-api-key": api_key})
            return "".join(part.get("text", "") for part in result["candidates"][0]["content"]["parts"]
                           if not part.get("thought"))
        except (KeyError, IndexError, TypeError) as error:
            raise LLMError(f"{provider} returned no usable model response.") from error

    return LLM(generate)
