from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ai.llm import PROMPT_VERSION, ollama_status, status_summary
from app.config import get_settings
from app.db import get_db
from app.followup.scheduler import process_org
from app.models import (
    Approval, AuditLog, AutomationPolicy, CacheEntry, Department, ExtractedItem, Meeting, Membership, Notification,
    NotificationPreference, Organization, Project, Role, SecurityEvent, Task, User, WorkflowRun, utcnow,
)
from app.observability import telemetry
from app.observability.writer import flush
from app.observability.audit import record_audit, record_security_event
from app.rag.retrieve import accessible_ids
from app.security.auth import Ctx, get_ctx, require
from app.security.rbac import PERMISSIONS, ROLES

router = APIRouter(tags=["admin"])


class RoleChangeIn(BaseModel):
    role_key: str = Field(pattern="^(org_admin|executive|dept_manager|organizer|employee|viewer)$")
    department_id: int | None = None


class PolicyIn(BaseModel):
    enabled: bool | None = None
    config: dict | None = None


class LLMSettingsIn(BaseModel):
    preferred_provider: str = Field(pattern="^(auto|ollama|rule_based)$")
    allow_external_for_non_sensitive: bool = False
    data_retention_days: int = Field(default=365, ge=7, le=3650)


class PrefIn(BaseModel):
    reminder_frequency_days: int = Field(ge=1, le=30)
    channels: list[str] = Field(default_factory=lambda: ["in_app", "slack"])
    muted: bool = False


# ------------------------------------------------------------------ dashboard
@router.get("/dashboard")
def dashboard(ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    flush()
    org = ctx.org_id
    meet_ids = accessible_ids(db, ctx)[0] or {-1}
    today = date.today()
    tasks = db.scalars(select(Task).where(Task.org_id == org, Task.parent_task_id.is_(None))).all()
    approved = [t for t in tasks if t.approval_status == "approved"]
    done = [t for t in approved if t.execution_status == "completed"]
    overdue = [t for t in approved if t.due_date and t.due_date < today and t.execution_status not in ("completed", "cancelled")]
    upcoming = sorted([t for t in approved if t.due_date and today <= t.due_date <= today + timedelta(days=14)
                       and t.execution_status != "completed"], key=lambda t: t.due_date)[:8]
    status_counts: dict[str, int] = {}
    for t in approved:
        status_counts[t.execution_status] = status_counts.get(t.execution_status, 0) + 1
    ideas = db.scalar(select(func.count()).select_from(ExtractedItem).where(
        ExtractedItem.org_id == org, ExtractedItem.category == "idea", ExtractedItem.meeting_id.in_(meet_ids))) or 0
    decisions = db.scalar(select(func.count()).select_from(ExtractedItem).where(
        ExtractedItem.org_id == org, ExtractedItem.category == "decision", ExtractedItem.meeting_id.in_(meet_ids))) or 0
    meetings_processed = db.scalar(select(func.count()).select_from(Meeting).where(
        Meeting.org_id == org, Meeting.id.in_(meet_ids), Meeting.status.notin_(["uploaded", "processing", "failed"]))) or 0
    activity = db.scalars(select(AuditLog).where(AuditLog.org_id == org).order_by(AuditLog.id.desc()).limit(15)).all()
    by_month: dict[str, int] = {}
    for m in db.scalars(select(Meeting).where(Meeting.org_id == org, Meeting.id.in_(meet_ids))).all():
        k = m.meeting_date.strftime("%Y-%m")
        by_month[k] = by_month.get(k, 0) + 1
    return {
        "meetings_processed": meetings_processed, "ideas_captured": ideas, "decisions_recorded": decisions,
        "tasks_generated": len(tasks), "tasks_awaiting_approval": sum(1 for t in tasks if t.approval_status == "pending"),
        "approvals_pending": db.scalar(select(func.count()).select_from(Approval).where(Approval.org_id == org, Approval.status == "pending")) or 0,
        "active_projects": db.scalar(select(func.count()).select_from(Project).where(Project.org_id == org, Project.status.in_(["active", "approved"]))) or 0,
        "overdue_tasks": len(overdue), "completion_rate": round(len(done) / len(approved) * 100, 1) if approved else 0.0,
        "task_status": status_counts, "meetings_by_month": dict(sorted(by_month.items())),
        "upcoming_deadlines": [{"id": t.id, "key": t.key, "title": t.title, "due_date": t.due_date.isoformat(),
                                "project_id": t.project_id, "status": t.execution_status} for t in upcoming],
        "overdue": [{"id": t.id, "key": t.key, "title": t.title, "due_date": t.due_date.isoformat(), "project_id": t.project_id} for t in overdue[:8]],
        "recent_activity": [{"action": a.action, "actor": a.actor_label, "outcome": a.outcome, "target": f"{a.target_type}:{a.target_id}",
                             "created_at": a.created_at.isoformat()} for a in activity],
    }


# ------------------------------------------------------------------ notifications & preferences
@router.get("/notifications")
def notifications(ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    q = select(Notification).where(Notification.org_id == ctx.org_id, Notification.user_id == ctx.user_id)
    rows = db.scalars(q.order_by(Notification.id.desc()).limit(50)).all()
    return [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link, "read": n.read_at is not None,
             "created_at": n.created_at.isoformat()} for n in rows]


@router.post("/notifications/{nid}/read")
def mark_read(nid: int, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    if not n or n.org_id != ctx.org_id or n.user_id != ctx.user_id:
        raise HTTPException(status_code=404, detail="Not found")
    n.read_at = utcnow()
    db.commit()
    return {"ok": True}


@router.get("/preferences")
def get_prefs(ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    p = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == ctx.user_id, NotificationPreference.org_id == ctx.org_id))
    return {"reminder_frequency_days": p.reminder_frequency_days if p else 2, "channels": p.channels if p else ["in_app", "slack"],
            "muted": p.muted if p else False}


@router.put("/preferences")
def put_prefs(body: PrefIn, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    p = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == ctx.user_id, NotificationPreference.org_id == ctx.org_id))
    if not p:
        p = NotificationPreference(user_id=ctx.user_id, org_id=ctx.org_id)
        db.add(p)
    p.reminder_frequency_days, p.channels, p.muted = body.reminder_frequency_days, [c for c in body.channels if c in ("in_app", "slack")], body.muted
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ follow-up
@router.post("/followup/run")
def run_followup(ctx: Ctx = Depends(require("reports.read")), db: Session = Depends(get_db)):
    if not ({"policies.manage", "tasks.approve"} & ctx.permissions):
        ctx.require("policies.manage")
    stats = process_org(db, ctx.org_id)
    record_audit(db, ctx.org_id, ctx.user_id, "followup.manual_run", "scheduler", "", details=stats)
    return stats


# ------------------------------------------------------------------ administration
@router.get("/admin/users")
def users(ctx: Ctx = Depends(require("users.manage")), db: Session = Depends(get_db)):
    rows = db.execute(select(User, Membership).join(Membership, Membership.user_id == User.id)
                      .where(Membership.org_id == ctx.org_id).order_by(User.id)).all()
    return [{"user_id": u.id, "name": u.name, "email": u.email, "is_active": u.is_active, "role": m.role.key,
             "department_id": m.department_id, "employee_id": m.employee_id, "membership_id": m.id} for u, m in rows]


@router.get("/admin/roles")
def roles(ctx: Ctx = Depends(require("users.manage"))):
    return {"roles": [{"key": k, "name": v["name"], "scope": v["scope"], "permissions": sorted(v["permissions"])} for k, v in ROLES.items()],
            "permissions": PERMISSIONS}


@router.patch("/admin/memberships/{membership_id}")
def change_role(membership_id: int, body: RoleChangeIn, ctx: Ctx = Depends(require("users.manage")), db: Session = Depends(get_db)):
    m = db.get(Membership, membership_id)
    if not m or m.org_id != ctx.org_id:
        raise HTTPException(status_code=404, detail="Not found")
    if m.user_id == ctx.user_id:
        record_security_event(db, ctx.org_id, ctx.user_id, "self_role_change_denied", "medium",
                              "Administrators cannot change their own role", {}, ctx.request_id)
        raise HTTPException(status_code=403, detail="You cannot change your own role")
    if body.department_id and not db.scalar(select(Department.id).where(Department.id == body.department_id, Department.org_id == ctx.org_id)):
        raise HTTPException(status_code=404, detail="Department not found")
    old = m.role.key
    m.role_id = db.scalar(select(Role.id).where(Role.key == body.role_key))
    m.department_id = body.department_id if body.department_id is not None else m.department_id
    db.execute(delete(CacheEntry).where(CacheEntry.org_id == ctx.org_id))  # permissions changed → invalidate cache
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "user.role_changed", "membership", m.id, details={"from": old, "to": body.role_key})
    return {"ok": True}


@router.get("/admin/policies")
def policies(ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AutomationPolicy).where(AutomationPolicy.org_id == ctx.org_id).order_by(AutomationPolicy.id)).all()
    return [{"id": p.id, "key": p.key, "description": p.description, "enabled": p.enabled, "config": p.config} for p in rows]


_POLICY_SAFE_KEYS = {"frequency_days", "days_before_due", "after_days_overdue", "allowed_kinds", "channels", "allowed_tools",
                     "allowed_fields", "internal_only"}


@router.patch("/admin/policies/{policy_id}")
def update_policy(policy_id: int, body: PolicyIn, ctx: Ctx = Depends(require("policies.manage")), db: Session = Depends(get_db)):
    p = db.get(AutomationPolicy, policy_id)
    if not p or p.org_id != ctx.org_id:
        raise HTTPException(status_code=404, detail="Not found")
    if body.config is not None:
        if set(body.config) - _POLICY_SAFE_KEYS:
            raise HTTPException(status_code=422, detail="Unknown policy keys")
        # Automation may never cover consequential writes: only reminders/reports/status-sync tools.
        if set(body.config.get("allowed_tools", [])) - {"slack.send_message", "jira.update_issue"}:
            raise HTTPException(status_code=422, detail="Automation policies cannot authorize these tools")
        if set(body.config.get("allowed_kinds", [])) - {"reminder", "escalation", "report"}:
            raise HTTPException(status_code=422, detail="Automation may only send reminders, escalations or reports")
        if set(body.config.get("allowed_fields", [])) - {"status"}:
            raise HTTPException(status_code=422, detail="Automation may only synchronize status")
        p.config = {**p.config, **body.config}
    if body.enabled is not None:
        p.enabled = body.enabled
    p.updated_by = ctx.user_id
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "policy.updated", "policy", p.key, details=body.model_dump(exclude_none=True))
    return {"ok": True}


@router.get("/admin/audit")
def audit(action: str | None = None, workflow_run_id: int | None = None, limit: int = 200,
          ctx: Ctx = Depends(require("audit.read")), db: Session = Depends(get_db)):
    flush()
    q = select(AuditLog).where(AuditLog.org_id == ctx.org_id)
    if action:
        q = q.where(AuditLog.action.like(f"{action[:60]}%"))
    if workflow_run_id:
        q = q.where(AuditLog.workflow_run_id == workflow_run_id)
    rows = db.scalars(q.order_by(AuditLog.id.desc()).limit(min(limit, 500))).all()
    return [{"id": a.id, "action": a.action, "actor": a.actor_label, "target_type": a.target_type, "target_id": a.target_id,
             "outcome": a.outcome, "details": a.details, "request_id": a.request_id, "workflow_run_id": a.workflow_run_id,
             "created_at": a.created_at.isoformat()} for a in rows]


@router.get("/admin/security-events")
def security_events(ctx: Ctx = Depends(require("security.read")), db: Session = Depends(get_db)):
    flush()
    rows = db.scalars(select(SecurityEvent).where(SecurityEvent.org_id == ctx.org_id).order_by(SecurityEvent.id.desc()).limit(200)).all()
    return [{"id": e.id, "event_type": e.event_type, "severity": e.severity, "description": e.description, "details": e.details,
             "user_id": e.user_id, "request_id": e.request_id, "created_at": e.created_at.isoformat()} for e in rows]


@router.get("/admin/llm")
def llm_settings(ctx: Ctx = Depends(require("observability.read")), db: Session = Depends(get_db)):
    st = get_settings()
    org = db.get(Organization, ctx.org_id)
    ok, models = ollama_status(force=True)
    from app.ai.embeddings import get_embedder
    from app.ai.transcription import status as stt
    return {"org_settings": (org.settings or {}).get("llm", {}), "prompt_version": PROMPT_VERSION,
            "ollama": {"base_url_configured": bool(st.ollama_base_url), "available": ok, "models": models,
                       "small_model": st.ollama_small_model, "large_model": st.ollama_large_model},
            "active_analyzer": f"ollama ({st.ollama_small_model}/{st.ollama_large_model})" if ok else
            status_summary()["active_for_meetings"],
            "external_llm": {"allowed": st.allow_external_llm, "configured": bool(st.external_llm_base_url and st.external_llm_model),
                             "model": st.external_llm_model if st.allow_external_llm else None,
                             "allowed_for_sensitive": st.external_llm_allow_sensitive,
                             "policy": "Never used for sensitive data unless EXTERNAL_LLM_ALLOW_SENSITIVE=true "
                                       "(fictional demo data only); disabled by default."},
            "embeddings": get_embedder().name, "transcription": stt(), "kb_version": org.kb_version}


@router.put("/admin/llm")
def put_llm_settings(body: LLMSettingsIn, ctx: Ctx = Depends(require("llm.manage")), db: Session = Depends(get_db)):
    org = db.get(Organization, ctx.org_id)
    org.settings = {**(org.settings or {}), "llm": body.model_dump()}
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "llm.settings_updated", "organization", org.id, details=body.model_dump())
    return {"ok": True}


@router.get("/admin/evaluations")
def evaluations(ctx: Ctx = Depends(require("observability.read"))):
    """Latest measured report written by `python -m evals.run` (fictional dataset; never fabricated)."""
    import json
    from pathlib import Path
    p = Path(__file__).resolve().parents[2] / "evals" / "results" / "latest.json"
    if not p.exists():
        return {"available": False, "hint": "Run: cd backend && .venv/bin/python -m evals.run"}
    return {"available": True, **json.loads(p.read_text())}


@router.get("/admin/observability")
def observability(ctx: Ctx = Depends(require("observability.read")), db: Session = Depends(get_db)):
    s = telemetry.summary(ctx.org_id)
    s["workflow_runs"] = dict(db.execute(select(WorkflowRun.status, func.count()).where(WorkflowRun.org_id == ctx.org_id)
                                         .group_by(WorkflowRun.status)).all())
    s["approvals"] = dict(db.execute(select(Approval.status, func.count()).where(Approval.org_id == ctx.org_id)
                                     .group_by(Approval.status)).all())
    s["security_events"] = dict(db.execute(select(SecurityEvent.event_type, func.count()).where(SecurityEvent.org_id == ctx.org_id)
                                           .group_by(SecurityEvent.event_type)).all())
    s["rejected_unauthorized_actions"] = sum(v for k, v in s["security_events"].items()
                                             if k.startswith("tool_") or k in ("permission_denied", "approval_unauthorized"))
    return s


@router.post("/admin/retention/run")
def retention(ctx: Ctx = Depends(require("org.manage")), db: Session = Depends(get_db)):
    """Deletes expired cache entries and read notifications older than the retention window."""
    org = db.get(Organization, ctx.org_id)
    days = ((org.settings or {}).get("llm", {}) or {}).get("data_retention_days", 365)
    cutoff = utcnow() - timedelta(days=days)
    c1 = db.execute(delete(CacheEntry).where(CacheEntry.org_id == ctx.org_id, CacheEntry.expires_at < utcnow())).rowcount
    c2 = db.execute(delete(Notification).where(Notification.org_id == ctx.org_id, Notification.read_at.is_not(None),
                                               Notification.created_at < cutoff)).rowcount
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "retention.run", "organization", ctx.org_id, details={"cache": c1, "notifications": c2})
    return {"deleted_cache_entries": c1, "deleted_notifications": c2, "retention_days": days}
