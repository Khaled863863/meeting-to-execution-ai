"""Pluggable LLM providers: routing by setting and data policy, the OpenAI-compatible provider against a fake
server, presets, and that the API key never shows up in telemetry or errors. No real model runs here."""
import json

import httpx
import pytest

from app.ai import analyzer, llm, providers
from app.config import Settings
from app.ingestion import Segment

REAL_OLLAMA_STATUS = llm.ollama_status
KEY = "sk-test-not-a-real-key-123"
SEGS = [
    Segment(0, "Layla: We decided to open the Zahle warehouse in March.", "Layla"),
    Segment(1, "Omar: I will draft the staffing plan by Friday.", "Omar"),
]
GOOD = {"executive_summary": "Zahle warehouse approved.",
        "decisions": [{"text": "Open the Zahle warehouse in March", "segments": [0]}]}


@pytest.fixture()
def settings(monkeypatch):
    s = llm.get_settings()

    def apply(**kw):
        base = {"llm_provider": "auto", "allow_external_llm": True, "external_llm_base_url": "https://llm.example/v1",
                "external_llm_model": "test-model", "external_llm_api_key": KEY, "external_llm_allow_sensitive": False}
        base.update(kw)
        for k, v in base.items():
            monkeypatch.setattr(s, k, v)
        return s
    monkeypatch.setattr(llm, "ollama_status", lambda force=False: (False, []))
    return apply


@pytest.fixture()
def events(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "record_event", lambda *a, **k: seen.append((a, k)))
    return seen


class FakeServer:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def post(self, url, json=None, headers=None, **kw):  # noqa: A002
        self.calls.append({"url": url, "json": json, "headers": headers or {}})
        status, body = self.replies.pop(0)
        req = httpx.Request("POST", url)
        if isinstance(body, str):
            return httpx.Response(status, request=req, text=body)
        return httpx.Response(status, request=req, json=body)


def completion(content):
    return {"choices": [{"message": {"content": content}}]}


def test_sensitive_meetings_need_explicit_demo_opt_in(settings, events):
    settings()
    assert llm.route("meeting_analysis", sensitive=True).provider == "rule_based"
    settings(external_llm_allow_sensitive=True)
    r = llm.route("meeting_analysis", sensitive=True)
    assert r.provider == "external" and r.model == "test-model" and "fictional demo data" in r.reason


def test_rule_based_setting_blocks_every_model(settings, events):
    settings(llm_provider="rule_based", external_llm_allow_sensitive=True)
    assert llm.route("meeting_analysis", sensitive=False).provider == "rule_based"


def test_ollama_setting_never_uses_hosted_provider(settings, events):
    settings(llm_provider="ollama", external_llm_allow_sensitive=True)
    r = llm.route("meeting_analysis", sensitive=False)
    assert r.provider == "rule_based" and "local LLM unavailable" in r.reason


def test_external_setting_skips_local_ollama(settings, events, monkeypatch):
    settings(llm_provider="external", external_llm_allow_sensitive=True)
    monkeypatch.setattr(llm, "ollama_status", REAL_OLLAMA_STATUS)
    probed = []
    monkeypatch.setattr(providers.OllamaProvider, "available",
                        lambda self, st, force=False: probed.append(1) or (True, ["qwen2.5:3b"]))
    assert llm.route("meeting_analysis", sensitive=True).provider == "external"
    assert probed == []  # Ollama is not even asked


def test_external_provider_request_shape_and_key_header(settings, events, monkeypatch):
    settings(external_llm_allow_sensitive=True)
    f = FakeServer((200, completion(json.dumps(GOOD))))
    monkeypatch.setattr(httpx, "post", f.post)
    out = analyzer.analyze(SEGS, "Ops sync", "Nahda Logistics")
    assert out.analyzer == "external:test-model" and out.summary_method == "llm_abstractive"
    call = f.calls[0]
    assert call["url"] == "https://llm.example/v1/chat/completions"
    assert call["headers"]["Authorization"] == f"Bearer {KEY}"
    assert call["json"]["response_format"] == {"type": "json_object"}
    assert call["json"]["model"] == "test-model"
    assert KEY not in repr(events)  # telemetry never carries the key


def test_server_without_json_mode_is_retried_without_it(settings, events, monkeypatch):
    settings(external_llm_allow_sensitive=True)
    f = FakeServer((400, "response_format is not supported"), (200, completion(json.dumps(GOOD))))
    monkeypatch.setattr(httpx, "post", f.post)
    out = analyzer.analyze(SEGS, "Ops sync", "Nahda Logistics")
    assert out.summary_method == "llm_abstractive"
    assert "response_format" in f.calls[0]["json"] and "response_format" not in f.calls[1]["json"]


def test_fenced_json_from_hosted_models_is_accepted(settings, events, monkeypatch):
    settings(external_llm_allow_sensitive=True)
    f = FakeServer((200, completion("```json\n" + json.dumps(GOOD) + "\n```")))
    monkeypatch.setattr(httpx, "post", f.post)
    out = analyzer.analyze(SEGS, "Ops sync", "Nahda Logistics")
    assert [d.text for d in out.analysis.decisions] == ["Open the Zahle warehouse in March"]


def test_auth_error_falls_back_without_leaking_body(settings, events, monkeypatch):
    settings(external_llm_allow_sensitive=True)
    f = FakeServer((401, f"invalid key {KEY}"))
    monkeypatch.setattr(httpx, "post", f.post)
    rt = llm.route("meeting_analysis", sensitive=True)
    with pytest.raises(llm.LLMUnavailable) as e:
        llm.chat_json(rt, "sys", "user")
    assert str(e.value) == "HTTP 401" and KEY not in str(e.value)
    f.replies.append((401, f"invalid key {KEY}"))
    out = analyzer.analyze(SEGS, "Ops sync", "Nahda Logistics")
    assert out.analyzer == "rule_based" and KEY not in " ".join(out.notes)


def test_unavailable_hosted_model_falls_back_to_labelled_analyzer(settings, events, monkeypatch):
    settings(external_llm_allow_sensitive=True)

    def boom(*a, **k):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(httpx, "post", boom)
    out = analyzer.analyze(SEGS, "Ops sync", "Nahda Logistics")
    assert out.analyzer == "rule_based"
    assert out.notes[0].startswith("LLM output invalid or unavailable")


def test_presets_fill_only_empty_fields():
    s = Settings(external_llm_preset="groq")
    assert s.external_llm_base_url == providers.PRESETS["groq"]["base_url"]
    assert s.external_llm_model == providers.PRESETS["groq"]["model"]
    s = Settings(external_llm_preset="Gemini", external_llm_model="my-model")
    assert s.external_llm_base_url.startswith("https://generativelanguage.googleapis.com")
    assert s.external_llm_model == "my-model"
    assert Settings(external_llm_preset="nope").external_llm_base_url is None


@pytest.mark.parametrize("content", ["[1, 2]", "not json", ""])
def test_extract_json_rejects_non_objects(content):
    with pytest.raises(ValueError):
        providers.extract_json(content)


def test_status_summary_reports_without_secrets(settings, events):
    settings(external_llm_allow_sensitive=True)
    s = llm.status_summary()
    assert s["external"]["usable"] and s["external"]["key_set"]
    assert s["active_for_meetings"] == "external (test-model)"
    assert KEY not in json.dumps(s)
