from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import hidden_project_ids, hidden_task_ids
from app.config import get_settings
from app.db import get_db
from app.integrations import gateway
from app.integrations.adapters import ADAPTERS, ToolUnavailable
from app.integrations.tools import FORBIDDEN_EXAMPLES, REGISTRY
from app.models import (
    AuditLog,
    ExternalMapping,
    IntegrationConnection,
    Project,
    SimJiraIssue,
    SimSlackMessage,
)
from app.observability.audit import record_audit
from app.observability.writer import flush
from app.security.auth import Ctx, require

router = APIRouter(prefix="/integrations", tags=["integrations"])


class ModeIn(BaseModel):
    mode: str = Field(pattern="^(demo|connected)$")


class ToolCallIn(BaseModel):
    args: dict = Field(default_factory=dict)


def _configured(provider: str) -> bool:
    st = get_settings()
    return {"jira": bool(st.jira_base_url and st.jira_email and st.jira_api_token),
            "slack": bool(st.slack_bot_token), "hr": bool(st.hr_api_base_url and st.hr_api_token)}[provider]


@router.get("")
def overview(ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    flush()
    conns = {c.provider: c for c in db.scalars(select(IntegrationConnection).where(IntegrationConnection.org_id == ctx.org_id)).all()}
    out = []
    for p in ("hr", "jira", "slack"):
        c = conns.get(p)
        mode = c.mode if c else "demo"
        out.append({
            "provider": p, "mode": mode, "status": c.status if c else "connected_demo",
            "credentials_configured": _configured(p), "verified": bool(c and c.verified),
            "verification_note": ("Simulated locally — no external calls are made." if mode == "demo" else
                                  "Connected mode is UNVERIFIED in this deployment unless tested with real credentials."),
            "last_sync_at": c.last_sync_at.isoformat() if c and c.last_sync_at else None, "scopes": c.scopes if c else [],
            "tools": [{"name": t.name, "purpose": t.purpose, "access": t.access, "permission": t.permission,
                       "requires_approval": t.requires_approval, "timeout_s": t.timeout_s, "output_schema": t.output_schema,
                       "input_schema": t.input_model.model_json_schema()} for t in REGISTRY.values() if t.provider == p]})
    activity = db.scalars(select(AuditLog).where(AuditLog.org_id == ctx.org_id, AuditLog.action.like("tool.%"))
                          .order_by(AuditLog.id.desc()).limit(40)).all()
    return {"integrations": out, "forbidden_tools_examples": FORBIDDEN_EXAMPLES,
            "recent_activity": [{"id": a.id, "action": a.action, "outcome": a.outcome, "actor": a.actor_label,
                                 "details": a.details, "created_at": a.created_at.isoformat()} for a in activity]}


@router.patch("/{provider}")
def set_mode(provider: str, body: ModeIn, ctx: Ctx = Depends(require("integrations.manage")), db: Session = Depends(get_db)):
    if provider not in ADAPTERS:
        raise HTTPException(status_code=404, detail="Unknown provider")
    c = db.scalar(select(IntegrationConnection).where(IntegrationConnection.org_id == ctx.org_id, IntegrationConnection.provider == provider))
    if not c:
        c = IntegrationConnection(org_id=ctx.org_id, provider=provider)
        db.add(c)
    if body.mode == "connected":
        try:
            ADAPTERS[provider][1](db, ctx.org_id)  # constructs only; validates configuration presence
            c.status = "connected_unverified"
        except ToolUnavailable as e:
            c.status = "unavailable"
            c.mode = "connected"
            db.commit()
            record_audit(db, ctx.org_id, ctx.user_id, "integration.mode_changed", "integration", provider,
                         details={"mode": "connected", "status": "unavailable"})
            return {"provider": provider, "mode": "connected", "status": "unavailable", "reason": str(e),
                    "note": "Capabilities are disabled until credentials are configured via environment variables."}
    else:
        c.status = "connected_demo"
    c.mode = body.mode
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "integration.mode_changed", "integration", provider, details={"mode": body.mode})
    return {"provider": provider, "mode": c.mode, "status": c.status}


def _hidden_keys(db: Session, ctx: Ctx) -> tuple[set[int], set[int], re.Pattern | None]:
    """Projects/tasks from meetings the caller may not see, and a matcher for their keys in simulated records."""
    hp = hidden_project_ids(db, ctx)
    ht = hidden_task_ids(db, ctx, hp)
    keys = [p.key for p in db.scalars(select(Project).where(Project.id.in_(hp))).all()] if hp else []
    rx = re.compile(r"\b(?:" + "|".join(re.escape(k) for k in keys) + r")\b") if keys else None
    return hp, ht, rx


@router.get("/jira/issues")
def jira_issues(ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(SimJiraIssue).where(SimJiraIssue.org_id == ctx.org_id).order_by(SimJiraIssue.id.desc()).limit(200)).all()
    _, _, rx = _hidden_keys(db, ctx)
    if rx:
        rows = [i for i in rows if not rx.search(i.project_key) and not rx.search(i.summary)]
    return [{"key": i.key, "summary": i.summary, "status": i.status, "assignee": i.assignee, "labels": i.labels,
             "due_date": i.due_date.isoformat() if i.due_date else None, "origin": i.origin, "simulated": True,
             "created_at": i.created_at.isoformat()} for i in rows]


@router.post("/jira/issues/{key}/status")
def jira_set_status(key: str, status: str = "In Progress", ctx: Ctx = Depends(require("integrations.manage")),
                    db: Session = Depends(get_db)):
    """DEMO ONLY: simulate a status change made by a person inside Jira, so status sync can be demonstrated."""
    i = db.scalar(select(SimJiraIssue).where(SimJiraIssue.org_id == ctx.org_id, SimJiraIssue.key == key))
    if not i or status not in ("To Do", "In Progress", "Blocked", "Done"):
        raise HTTPException(status_code=404, detail="Not found")
    i.status = status
    db.commit()
    return {"key": key, "status": status, "simulated": True}


@router.get("/slack/messages")
def slack_messages(ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(SimSlackMessage).where(SimSlackMessage.org_id == ctx.org_id).order_by(SimSlackMessage.id.desc()).limit(200)).all()
    _, _, rx = _hidden_keys(db, ctx)
    if rx:
        rows = [m for m in rows if not rx.search(m.text)]
    return [{"id": m.id, "channel": m.channel, "recipient": m.recipient, "author": m.author, "text": m.text, "kind": m.kind,
             "origin": m.origin, "simulated": True, "created_at": m.created_at.isoformat()} for m in rows]


@router.get("/mappings")
def mappings(ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(ExternalMapping).where(ExternalMapping.org_id == ctx.org_id).order_by(ExternalMapping.id.desc()).limit(200)).all()
    hp, ht, _ = _hidden_keys(db, ctx)
    rows = [m for m in rows if not ((m.local_type == "task" and m.local_id in ht) or (m.local_type == "project" and m.local_id in hp))]
    return [{"provider": m.provider, "local_type": m.local_type, "local_id": m.local_id, "external_id": m.external_id,
             "simulated": m.simulated, "created_at": m.created_at.isoformat()} for m in rows]


@router.post("/tools/{tool}")
def call_tool(tool: str, body: ToolCallIn, ctx: Ctx = Depends(require("tasks.read")), db: Session = Depends(get_db)):
    """Direct tool invocation through the gateway (read tools for users; writes are refused without approval).
    Useful to demonstrate that the policy layer — not the UI — enforces permissions."""
    try:
        r = gateway.invoke(db, gateway.Actor.from_ctx(ctx), tool, body.args)
        db.commit()
        return {"tool": tool, "ok": True, "simulated": r.simulated, "data": r.data}
    except gateway.ToolDenied as e:
        raise HTTPException(status_code=403, detail=f"Blocked by policy: {e.reason}")
    except gateway.ToolFailed as e:
        raise HTTPException(status_code=502, detail=f"Tool failed: {e}")
