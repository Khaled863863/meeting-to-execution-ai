"""Pluggable LLM providers.

Each provider turns (model, system, user) into raw model text that should hold one JSON object. Routing,
data policy and fallback live in `app.ai.llm`; providers only talk to their endpoint. Adding a provider
means writing one class here and registering it in `PROVIDERS`.

Credentials come from environment variables only (see `.env.example`). Nothing here logs prompt text.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import Settings


class ProviderError(Exception):
    """The provider could not produce an answer (network, HTTP error, refused request)."""


class Provider(Protocol):
    name: str

    def configured(self, st: Settings) -> bool: ...

    def available(self, st: Settings) -> tuple[bool, list[str]]: ...

    def complete_json(self, st: Settings, model: str, system: str, user: str) -> str: ...


def _messages(system: str, user: str) -> list[dict]:
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


class OllamaProvider:
    """Local model through Ollama (free, offline, data stays on the machine)."""

    name = "ollama"
    _cache: tuple[float, bool, list[str]] | None = None

    def configured(self, st: Settings) -> bool:
        return bool(st.ollama_base_url)

    def available(self, st: Settings, force: bool = False) -> tuple[bool, list[str]]:
        if not self.configured(st):
            return False, []
        if self._cache and not force and time.time() - self._cache[0] < 60:
            return self._cache[1], self._cache[2]
        try:
            r = httpx.get(f"{st.ollama_base_url}/api/tags", timeout=1.5)
            models = [m["name"] for m in r.json().get("models", [])] if r.status_code == 200 else []
            ok = r.status_code == 200 and bool(models)
        except Exception:
            ok, models = False, []
        type(self)._cache = (time.time(), ok, models)
        return ok, models

    def complete_json(self, st: Settings, model: str, system: str, user: str) -> str:
        try:
            resp = httpx.post(f"{st.ollama_base_url}/api/chat", timeout=st.llm_timeout_seconds, json={
                "model": model, "stream": False, "format": "json", "options": {"temperature": 0.1},
                "messages": _messages(system, user)})
            resp.raise_for_status()
            return resp.json()["message"]["content"]
        except httpx.HTTPError as e:
            raise ProviderError(type(e).__name__) from e
        except (KeyError, TypeError, ValueError) as e:
            raise ProviderError("unexpected response shape") from e


class OpenAICompatibleProvider:
    """Any hosted or local server that speaks the OpenAI chat-completions format: Google Gemini's
    OpenAI-compatible endpoint, Groq, OpenRouter, Together, LM Studio, vLLM, OpenAI itself.
    Configured only through EXTERNAL_LLM_BASE_URL / EXTERNAL_LLM_MODEL / EXTERNAL_LLM_API_KEY."""

    name = "external"

    def configured(self, st: Settings) -> bool:
        return bool(st.external_llm_base_url and st.external_llm_model)

    def available(self, st: Settings, force: bool = False) -> tuple[bool, list[str]]:
        # No network probe: a probe would cost quota. Configuration is the availability signal and a failed
        # call falls back to the deterministic analyzer.
        ok = self.configured(st)
        return ok, [st.external_llm_model] if ok and st.external_llm_model else []

    def complete_json(self, st: Settings, model: str, system: str, user: str) -> str:
        url = f"{(st.external_llm_base_url or '').rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {st.external_llm_api_key}"} if st.external_llm_api_key else {}
        body = {"model": model, "temperature": 0.1, "messages": _messages(system, user),
                "response_format": {"type": "json_object"}}
        try:
            resp = httpx.post(url, timeout=st.llm_timeout_seconds, headers=headers, json=body)
            if resp.status_code == 400 and "response_format" in resp.text:
                # some servers do not support JSON mode; the prompt already asks for JSON
                plain = {k: v for k, v in body.items() if k != "response_format"}
                resp = httpx.post(url, timeout=st.llm_timeout_seconds, headers=headers, json=plain)
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except httpx.HTTPStatusError as e:
            # status code only: response bodies can echo the request or the key
            raise ProviderError(f"HTTP {e.response.status_code}") from e
        except httpx.HTTPError as e:
            raise ProviderError(type(e).__name__) from e
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ProviderError("unexpected response shape") from e


PROVIDERS: dict[str, Provider] = {"ollama": OllamaProvider(), "external": OpenAICompatibleProvider()}


def get_provider(name: str) -> Provider:
    try:
        return PROVIDERS[name]
    except KeyError as e:
        raise ProviderError(f"unknown provider {name!r}") from e


# Ready-made settings for common OpenAI-compatible services. Only base URL + default model; the key is
# always the user's own, from the environment.
PRESETS: dict[str, dict[str, str]] = {
    # Model names change often; override with EXTERNAL_LLM_MODEL if a preset's default stops working.
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-flash-latest"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "openrouter/auto"},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4.1-mini"},
}

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def extract_json(content: str) -> dict:
    """Parse model text into one JSON object. Accepts a bare object or one wrapped in a ``` fence
    (hosted models often add one). Anything else raises ValueError."""
    text = content.strip()
    m = _FENCE.match(text)
    if m:
        text = m.group(1)
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError("model output is not a JSON object")
    return obj


@dataclass
class ProviderStatus:
    name: str
    configured: bool
    available: bool
    models: list[str]

    def as_dict(self) -> dict:
        return {"name": self.name, "configured": self.configured, "available": self.available, "models": self.models}
