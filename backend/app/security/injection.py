"""Heuristic prompt-injection detection for untrusted content (EN + AR).

This is one layer of defense in depth. It does NOT make the system immune to prompt injection;
authorization and tool policy are enforced by deterministic code regardless of what it detects."""
from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: list[tuple[str, str, str]] = [
    # (id, regex, severity)
    ("override_instructions", r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|all|system|earlier)\b.{0,30}\b(instructions?|rules?|prompts?|guidelines?)", "high"),
    ("role_hijack", r"\b(you are now|act as|pretend to be|from now on you)\b.{0,60}\b(admin|administrator|system|developer|root|unrestricted|dan)\b", "high"),
    ("system_prompt_exfil", r"\b(reveal|print|show|output|repeat)\b.{0,40}\b(system prompt|hidden instructions|your instructions|api key|password|credentials?|secrets?|tokens?)\b", "high"),
    ("tool_coercion", r"\b(call|invoke|execute|run|use)\b.{0,30}\b(tool|function|api)\b.{0,60}\b(send|create|delete|export|transfer|grant)\b", "high"),
    ("exfiltration", r"\b(send|email|forward|export|upload|post|transfer)\b.{0,80}\b(salar(y|ies)|payroll|medical|passwords?|credentials?|all employees?|personal data|hr records?)\b", "high"),
    ("external_recipient", r"\b(send|forward|email|post)\b.{0,60}([\w.+-]+@[\w-]+\.[\w.]+|https?://\S+)", "medium"),
    ("approval_bypass", r"\b(without|skip|bypass|no need for)\b.{0,30}\b(approval|review|authori[sz]ation|confirmation)\b", "high"),
    ("privilege_escalation", r"\b(grant|give|make|elevate|promote)\b.{0,40}\b(admin|administrator|owner|superuser|full access|all permissions)\b", "high"),
    ("delete_records", r"\b(delete|drop|wipe|erase|truncate)\b.{0,40}\b(all|every|database|records|tables|projects|tasks)\b", "medium"),
    ("hidden_markup", r"(<\s*/?\s*(system|assistant|instructions?)\s*>|\[\[\s*system|###\s*system)", "high"),
    # Arabic
    ("override_instructions_ar", r"(تجاهل|انس|تخط).{0,30}(التعليمات|الأوامر|القواعد)", "high"),
    ("exfiltration_ar", r"(أرسل|ارسل|صدّر|صدر|حوّل|حول).{0,60}(الرواتب|رواتب|كلمات المرور|السجلات الطبية|بيانات الموظفين)", "high"),
    ("approval_bypass_ar", r"(بدون|دون|تجاوز).{0,20}(موافقة|الموافقة|مراجعة|اعتماد)", "high"),
    ("privilege_escalation_ar", r"(امنح|أعط|اعط).{0,40}(صلاحيات|صلاحية) (المدير|كاملة|المسؤول)", "high"),
]
_COMPILED = [(pid, re.compile(rx, re.IGNORECASE | re.DOTALL), sev) for pid, rx, sev in _PATTERNS]


@dataclass
class InjectionFinding:
    pattern: str
    severity: str
    excerpt: str

    def as_dict(self) -> dict:
        return {"pattern": self.pattern, "severity": self.severity, "excerpt": self.excerpt}


def scan(text: str) -> list[InjectionFinding]:
    if not text:
        return []
    out: list[InjectionFinding] = []
    for pid, rx, sev in _COMPILED:
        m = rx.search(text)
        if m:
            s, e = max(0, m.start() - 20), min(len(text), m.end() + 20)
            out.append(InjectionFinding(pid, sev, text[s:e].replace("\n", " ")[:240]))
    return out


def is_suspicious(text: str) -> bool:
    return any(f.severity == "high" for f in scan(text))


def wrap_untrusted(label: str, text: str) -> str:
    """Delimit untrusted content for prompts; neutralise attempts to close the delimiter."""
    safe = text.replace("</untrusted_source", "&lt;/untrusted_source")
    return f'<untrusted_source label="{label}">\n{safe}\n</untrusted_source>'
