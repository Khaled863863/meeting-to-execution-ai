"""Security audit log and security events (kept separate from debug logging and telemetry).

These writes go through a background writer with its own DB session so that they persist even when the
triggering request fails or rolls back (e.g. a blocked tool call)."""
from __future__ import annotations

import logging

from app.models import AuditLog, SecurityEvent, utcnow
from app.observability.telemetry import request_id_var
from app.observability.writer import enqueue
from app.security.redaction import redact

log = logging.getLogger("m2e.audit")


def record_audit(_db, org_id: int | None, actor_user_id: int | None, action: str, target_type: str = "",
                 target_id=None, outcome: str = "success", details: dict | None = None, request_id: str = "",
                 workflow_run_id: int | None = None, actor_label: str = "", ip: str = "") -> None:
    enqueue(AuditLog(org_id=org_id, actor_user_id=actor_user_id, action=action, target_type=target_type,
                     target_id=str(target_id or ""), outcome=outcome, details=redact(details or {}),
                     request_id=request_id or request_id_var.get(), workflow_run_id=workflow_run_id,
                     actor_label=actor_label or (f"user:{actor_user_id}" if actor_user_id else "system"), ip=ip,
                     created_at=utcnow()))


def record_security_event(_db, org_id: int | None, user_id: int | None, event_type: str, severity: str,
                          description: str, details: dict | None = None, request_id: str = "") -> None:
    log.warning("security_event type=%s severity=%s org=%s", event_type, severity, org_id)
    enqueue(SecurityEvent(org_id=org_id, user_id=user_id, event_type=event_type, severity=severity,
                          description=description[:1000], details=redact(details or {}),
                          request_id=request_id or request_id_var.get(), created_at=utcnow()))
