"""LLM providers and routing. Local-first: Ollama when reachable; the deterministic rule-based path
is used otherwise and is always labelled as such. External providers are opt-in and never receive
sensitive data during fallback."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.config import get_settings
from app.observability.telemetry import estimate_tokens, record_event

PROMPT_VERSION = "2026.12.1"
PROMPT_DIR = Path(__file__).parent / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


class LLMUnavailable(Exception):
    pass


class LLMOutputInvalid(Exception):
    pass


_availability: dict[str, tuple[float, bool, list[str]]] = {}


def ollama_status(force: bool = False) -> tuple[bool, list[str]]:
    st = get_settings()
    if st.llm_provider == "rule_based":
        return False, []
    cached = _availability.get("ollama")
    if cached and not force and time.time() - cached[0] < 60:
        return cached[1], cached[2]
    try:
        r = httpx.get(f"{st.ollama_base_url}/api/tags", timeout=1.5)
        models = [m["name"] for m in r.json().get("models", [])] if r.status_code == 200 else []
        ok = r.status_code == 200 and bool(models)
    except Exception:
        ok, models = False, []
    _availability["ollama"] = (time.time(), ok, models)
    return ok, models


@dataclass
class Route:
    provider: str  # ollama | external | rule_based
    model: str
    reason: str


def route(task: str, *, sensitive: bool = True, language: str = "en", text_len: int = 0,
          org_id: int | None = None, workflow_run_id: int | None = None) -> Route:
    """Deterministic routing by task complexity, sensitivity, language, availability and limits."""
    st = get_settings()
    simple_tasks = {"classify", "language_detect", "keyword"}
    ok, models = ollama_status()
    if task in simple_tasks:
        r = Route("rule_based", "deterministic", "simple classification uses deterministic processing")
    elif ok:
        complex_task = task in {"project_generation", "task_decomposition"} or text_len > 6000
        want = st.ollama_large_model if complex_task else st.ollama_small_model
        model = want if want in models else (models[0] if models else want)
        r = Route("ollama", model, f"local model ({'complex' if complex_task else 'standard'} task, "
                                   f"{'sensitive data stays local' if sensitive else 'local-first'}, lang={language})")
    elif st.allow_external_llm and not sensitive and st.external_llm_base_url and st.external_llm_model:
        r = Route("external", st.external_llm_model, "local model unavailable; external allowed for non-sensitive data")
    else:
        why = "local LLM unavailable"
        if sensitive and st.allow_external_llm:
            why += "; external provider not used because data is sensitive"
        r = Route("rule_based", "deterministic-analyzer", why + " → deterministic fallback (not AI inference)")
    record_event("routing", task, org_id=org_id, workflow_run_id=workflow_run_id,
                 data={"provider": r.provider, "model": r.model, "reason": r.reason, "language": language})
    return r


def chat_json(rt: Route, system: str, user: str, *, org_id: int | None = None,
              workflow_run_id: int | None = None, name: str = "llm") -> dict:
    st = get_settings()
    t0 = time.perf_counter()
    status = "ok"
    try:
        if rt.provider == "ollama":
            resp = httpx.post(f"{st.ollama_base_url}/api/chat", timeout=st.llm_timeout_seconds, json={
                "model": rt.model, "stream": False, "format": "json", "options": {"temperature": 0.1},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            resp.raise_for_status()
            content = resp.json()["message"]["content"]
        elif rt.provider == "external":
            resp = httpx.post(f"{st.external_llm_base_url.rstrip('/')}/chat/completions", timeout=st.llm_timeout_seconds,
                              headers={"Authorization": f"Bearer {st.external_llm_api_key or ''}"},
                              json={"model": rt.model, "temperature": 0.1, "response_format": {"type": "json_object"},
                                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        else:
            raise LLMUnavailable("no LLM route")
        try:
            return json.loads(content)
        except json.JSONDecodeError as e:
            status = "invalid_output"
            raise LLMOutputInvalid(str(e)) from e
    except httpx.HTTPError as e:
        status = "unavailable"
        raise LLMUnavailable(type(e).__name__) from e
    finally:
        # telemetry: sizes only, never prompt text
        record_event("model_request", name, org_id=org_id, workflow_run_id=workflow_run_id, status=status,
                     latency_ms=(time.perf_counter() - t0) * 1000, tokens_in=estimate_tokens(system + user),
                     provider=rt.provider, data={"model": rt.model, "prompt_version": PROMPT_VERSION})
