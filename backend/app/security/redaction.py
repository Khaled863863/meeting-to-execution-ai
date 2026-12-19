"""Redaction for logs and telemetry."""
from __future__ import annotations

import logging
import re

_SENSITIVE_KEYS = re.compile(r"(password|secret|token|api[_-]?key|authorization|cookie|csrf|credential)", re.I)
_PATTERNS = [
    (re.compile(r"xox[abpr]-[A-Za-z0-9-]{8,}"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|token)\s*[:=]\s*(?!\[REDACTED)[^\s,;]+"),
     r"\1=[REDACTED]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[EMAIL]"),
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[NUMBER]"),
]


def redact_text(s: str) -> str:
    for rx, rep in _PATTERNS:
        s = rx.sub(rep, s)
    return s


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if _SENSITIVE_KEYS.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            record.args = tuple(redact_text(a) if isinstance(a, str) else a for a in record.args)
        return True
