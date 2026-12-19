"""Approval records bound to an exact payload hash, approver scope, organization and expiry."""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Approval, utcnow
from app.security.rbac import ACTION_PERMISSIONS


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def tool_call_hash(tool: str, args: dict) -> str:
    return hashlib.sha256(canonical_json({"tool": tool, "args": args}).encode()).hexdigest()


def create_approval(db: Session, *, org_id: int, action_type: str, title: str, summary: str, payload: dict,
                    target_type: str, target_id: int | None, department_id: int | None, requested_by: int | None,
                    evidence: list | None = None, risk_level: str = "medium", workflow_run_id: int | None = None) -> Approval:
    a = Approval(org_id=org_id, action_type=action_type, title=title[:300], summary=summary, payload=payload,
                 payload_hash=payload_hash(payload), target_type=target_type, target_id=target_id,
                 required_permission=ACTION_PERMISSIONS[action_type], department_id=department_id,
                 requested_by=requested_by, evidence=evidence or [], risk_level=risk_level,
                 workflow_run_id=workflow_run_id,
                 expires_at=utcnow() + timedelta(hours=get_settings().approval_ttl_hours))
    db.add(a)
    db.flush()
    return a


def is_expired(a: Approval) -> bool:
    return a.expires_at < utcnow()


def integrity_ok(a: Approval) -> bool:
    """The stored payload must still match the hash that was presented for approval."""
    return payload_hash(a.payload) == a.payload_hash


def supersede(db: Session, old: Approval, new_payload: dict, requested_by: int | None, summary_suffix: str = "") -> Approval:
    """Any material payload change requires a NEW approval; the old one can never be executed."""
    new = create_approval(db, org_id=old.org_id, action_type=old.action_type, title=old.title,
                          summary=old.summary + summary_suffix, payload=new_payload, target_type=old.target_type,
                          target_id=old.target_id, department_id=old.department_id, requested_by=requested_by,
                          evidence=old.evidence, risk_level=old.risk_level, workflow_run_id=old.workflow_run_id)
    old.status = "superseded"
    old.superseded_by = new.id
    return new
