"""LLM routing and calls. Local-first: Ollama when reachable, then an optional OpenAI-compatible hosted
provider (only when the data policy allows it), otherwise the deterministic rule-based path, which is
always labelled as such. The HTTP details of each provider live in `app.ai.providers`.

LLM_PROVIDER:
  auto       Ollama -> external (if allowed for this data) -> deterministic analyzer
  ollama     Ollama only, deterministic analyzer if it is not running
  external   hosted provider only (if allowed for this data), deterministic analyzer otherwise
  rule_based never call a model
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import httpx  # noqa: F401  (tests patch llm.httpx.post, which is the shared httpx module)

from app.ai import providers
from app.ai.providers import ProviderError, extract_json
from app.config import get_settings
from app.observability.telemetry import estimate_tokens, record_event

PROMPT_VERSION = "2026.12.2"
PROMPT_DIR = Path(__file__).parent / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


class LLMUnavailable(Exception):
    pass


class LLMOutputInvalid(Exception):
    pass


def ollama_status(force: bool = False) -> tuple[bool, list[str]]:
    st = get_settings()
    if st.llm_provider in ("rule_based", "external"):
        return False, []
    return providers.get_provider("ollama").available(st, force=force)


def external_status() -> tuple[bool, str]:
    """(usable, why not) for the hosted provider, ignoring the per-request sensitivity check."""
    st = get_settings()
    if st.llm_provider in ("rule_based", "ollama"):
        return False, f"LLM_PROVIDER={st.llm_provider}"
    if not st.allow_external_llm:
        return False, "external provider disabled (ALLOW_EXTERNAL_LLM=false)"
    if not providers.get_provider("external").configured(st):
        return False, "external provider not configured"
    return True, ""


@dataclass
class Route:
    provider: str  # ollama | external | rule_based
    model: str
    reason: str


def route(task: str, *, sensitive: bool = True, language: str = "en", text_len: int = 0,
          org_id: int | None = None, workflow_run_id: int | None = None) -> Route:
    """Deterministic routing by setting, task complexity, sensitivity, language and availability.
    The model never takes part in this decision."""
    st = get_settings()
    simple_tasks = {"classify", "language_detect", "keyword"}
    ok, models = ollama_status()
    ext_ok, ext_why = external_status()
    ext_allowed = ext_ok and (not sensitive or st.external_llm_allow_sensitive)
    if task in simple_tasks:
        r = Route("rule_based", "deterministic", "simple classification uses deterministic processing")
    elif ok:
        complex_task = task in {"project_generation", "task_decomposition"} or text_len > 6000
        want = st.ollama_large_model if complex_task else st.ollama_small_model
        model = want if want in models else (models[0] if models else want)
        r = Route("ollama", model, f"local model ({'complex' if complex_task else 'standard'} task, "
                                   f"{'sensitive data stays local' if sensitive else 'local-first'}, lang={language})")
    elif ext_allowed:
        why = ("external allowed for non-sensitive data" if not sensitive
               else "external allowed for sensitive data by EXTERNAL_LLM_ALLOW_SENSITIVE (fictional demo data only)")
        r = Route("external", st.external_llm_model or "", f"hosted model ({why}), lang={language}")
    else:
        if st.llm_provider == "rule_based":
            why = "LLM_PROVIDER=rule_based"
        else:
            why = "local LLM unavailable"
            if ext_ok and sensitive:
                why += "; external provider not used because data is sensitive"
            elif st.llm_provider in ("auto", "external") and ext_why:
                why += f"; {ext_why}"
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
        if rt.provider == "rule_based":
            raise LLMUnavailable("no LLM route")
        try:
            content = providers.get_provider(rt.provider).complete_json(st, rt.model, system, user)
        except ProviderError as e:
            status = "unavailable"
            raise LLMUnavailable(str(e)) from e
        try:
            return extract_json(content)
        except ValueError as e:  # JSONDecodeError is a ValueError
            status = "invalid_output"
            raise LLMOutputInvalid(str(e)) from e
    finally:
        # telemetry: sizes only, never prompt text
        record_event("model_request", name, org_id=org_id, workflow_run_id=workflow_run_id, status=status,
                     latency_ms=(time.perf_counter() - t0) * 1000, tokens_in=estimate_tokens(system + user),
                     provider=rt.provider, data={"model": rt.model, "prompt_version": PROMPT_VERSION})


def status_summary() -> dict:
    """What the app would use right now, for /api/health, the admin page and `python -m app.ai.check`."""
    st = get_settings()
    ok, models = ollama_status()
    ext_ok, ext_why = external_status()
    if ok:
        active = f"ollama ({st.ollama_small_model})"
    elif ext_ok and st.external_llm_allow_sensitive:
        active = f"external ({st.external_llm_model})"
    elif ext_ok:
        active = "rule_based for meetings (sensitive); external only for non-sensitive tasks"
    else:
        active = "rule_based — deterministic fallback, NOT AI inference"
    return {"setting": st.llm_provider, "active_for_meetings": active,
            "ollama": {"available": ok, "models": models},
            "external": {"usable": ext_ok, "why_not": ext_why or None, "model": st.external_llm_model if ext_ok else None,
                         "allowed_for_sensitive": st.external_llm_allow_sensitive,
                         "key_set": bool(st.external_llm_api_key)}}
