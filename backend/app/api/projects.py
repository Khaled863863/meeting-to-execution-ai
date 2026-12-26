from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import get_owned, hidden_project_ids, lookup_maps, ser_approval, ser_project, ser_task
from app.approvals import create_approval
from app.db import get_db
from app.execution import _norm
from app.integrations import gateway
from app.models import (
    Approval, EmployeeProfile, ExternalMapping, FollowUpSchedule, ProgressReport, Project, Task, TaskDependency,
)
from app.observability.audit import record_audit
from app.planning import validation
from app.reports import project_metrics, project_report
from app.security.auth import Ctx, get_ctx, require

router = APIRouter(tags=["projects"])


class TaskProgressIn(BaseModel):
    progress: int | None = Field(default=None, ge=0, le=100)
    execution_status: str | None = Field(default=None, pattern="^(not_started|in_progress|blocked|completed)$")
    blocker_note: str | None = Field(default=None, max_length=2000)


class TaskChangeIn(BaseModel):
    due_date: date | None = None
    assignee_employee_id: int | None = None
    reason: str = Field(default="", max_length=1000)


class DraftTaskEdit(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    description: str | None = Field(default=None, max_length=8000)
    priority: str | None = Field(default=None, pattern="^(low|medium|high)$")
    due_date: date | None = None
    estimated_effort_hours: float | None = Field(default=None, ge=0, le=2000)


class DependencyIn(BaseModel):
    depends_on_task_id: int


@router.get("/projects")
def list_projects(status: str | None = None, ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    q = select(Project).where(Project.org_id == ctx.org_id)
    if status:
        q = q.where(Project.status == status)
    depts, emps = lookup_maps(db, ctx.org_id)
    hidden = hidden_project_ids(db, ctx)
    out = []
    for p in db.scalars(q.order_by(Project.id.desc())).all():
        if p.id in hidden:
            continue
        d = ser_project(p, depts, emps)
        d["metrics"] = project_metrics(db, p)
        out.append(d)
    return out


def _edges(db: Session, org_id: int) -> list[tuple[int, int]]:
    return [(d.task_id, d.depends_on_task_id) for d in db.execute(
        select(TaskDependency).join(Task, Task.id == TaskDependency.task_id).where(Task.org_id == org_id)).scalars().all()]


@router.get("/projects/{project_id}")
def project_detail(project_id: int, ctx: Ctx = Depends(require("projects.read")), db: Session = Depends(get_db)):
    p = get_owned(db, Project, project_id, ctx)
    depts, emps = lookup_maps(db, ctx.org_id)
    tasks = db.scalars(select(Task).where(Task.project_id == p.id).order_by(Task.id)).all()
    if ctx.role_key == "employee":  # least privilege: employees see their own tasks' details only
        tasks = [t for t in tasks if t.assignee_id == ctx.employee_id or t.parent_task_id is None]
    ids = {t.id for t in tasks}
    all_edges = _edges(db, ctx.org_id)
    edges = [(a, b) for a, b in all_edges if a in ids or b in ids]
    ext_ids = {b for _, b in edges if b not in ids}
    ext_tasks = db.scalars(select(Task).where(Task.id.in_(ext_ids or {-1}), Task.org_id == ctx.org_id)).all()
    caps = {e.id: e.capacity_hours_per_week for e in db.scalars(select(EmployeeProfile).where(EmployeeProfile.org_id == ctx.org_id))}
    tdicts = [{"id": t.id, "key": t.key, "title": t.title, "start_date": t.start_date, "due_date": t.due_date,
               "assignee_id": t.assignee_id, "estimated_effort_hours": t.estimated_effort_hours,
               "execution_status": t.execution_status} for t in list(tasks) + list(ext_tasks)]
    warnings = validation.validate_plan(tdicts, edges, caps)
    maps = {m.local_id: {"external_id": m.external_id, "url": m.external_url, "simulated": m.simulated}
            for m in db.scalars(select(ExternalMapping).where(ExternalMapping.org_id == ctx.org_id,
                                                              ExternalMapping.local_type == "task",
                                                              ExternalMapping.local_id.in_(ids or {-1}))).all()}
    approvals = db.scalars(select(Approval).where(Approval.org_id == ctx.org_id, Approval.target_type == "project",
                                                  Approval.target_id == p.id).order_by(Approval.id.desc())).all()
    reports = db.scalars(select(ProgressReport).where(ProgressReport.project_id == p.id).order_by(ProgressReport.id.desc()).limit(5)).all()
    schedules = db.scalars(select(FollowUpSchedule).where(FollowUpSchedule.project_id == p.id)).all()
    return {"project": ser_project(p, depts, emps), "metrics": project_metrics(db, p),
            "tasks": [{**ser_task(t, emps), "external": maps.get(t.id)} for t in tasks],
            "external_dependencies": [ser_task(t, emps) for t in ext_tasks],
            "dependencies": [{"task_id": a, "depends_on_task_id": b} for a, b in edges],
            "warnings": warnings, "approvals": [ser_approval(a) for a in approvals],
            "reports": [{"id": r.id, "kind": r.kind, "title": r.title, "body": r.body, "created_at": r.created_at.isoformat()} for r in reports],
            "followups": [{"id": s.id, "kind": s.kind, "task_id": s.task_id, "frequency_days": s.frequency_days,
                           "next_run_at": s.next_run_at.isoformat(), "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
                           "enabled": s.enabled} for s in schedules]}


@router.get("/tasks")
def list_tasks(mine: bool = False, ctx: Ctx = Depends(require("tasks.read")), db: Session = Depends(get_db)):
    q = select(Task).where(Task.org_id == ctx.org_id, Task.parent_task_id.is_(None))
    if mine or ctx.role_key == "employee":
        q = q.where(Task.assignee_id == (ctx.employee_id or -1))
    _, emps = lookup_maps(db, ctx.org_id)
    hidden = hidden_project_ids(db, ctx)
    return [ser_task(t, emps) for t in db.scalars(q.order_by(Task.due_date)).all() if t.project_id not in hidden]


def _sync_status_to_jira(db: Session, ctx: Ctx, t: Task) -> dict | None:
    mp = db.scalar(select(ExternalMapping).where(ExternalMapping.org_id == ctx.org_id, ExternalMapping.provider == "jira",
                                                 ExternalMapping.local_type == "task", ExternalMapping.local_id == t.id))
    if not mp:
        return None
    status = {"not_started": "To Do", "in_progress": "In Progress", "blocked": "Blocked", "completed": "Done"}[t.execution_status]
    try:
        r = gateway.invoke(db, gateway.system_actor(ctx.org_id, origin="status_sync"), "jira.update_issue",
                           {"key": mp.external_id, "status": status}, policy_key="auto_sync_status")
        return {"synced": True, "key": mp.external_id, "simulated": r.simulated}
    except (gateway.ToolDenied, gateway.ToolFailed) as e:
        return {"synced": False, "reason": getattr(e, "reason", str(e))}


@router.patch("/tasks/{task_id}/progress")
def update_progress(task_id: int, body: TaskProgressIn, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    t = get_owned(db, Task, task_id, ctx)
    own = ctx.employee_id is not None and t.assignee_id == ctx.employee_id
    in_scope = "tasks.update" in ctx.permissions and (ctx.role_key != "dept_manager" or t.department_id == ctx.department_id)
    if not ((own and "tasks.update_own" in ctx.permissions) or in_scope):
        ctx.require("tasks.update")  # records the denial and raises 403
        raise HTTPException(status_code=403, detail="Outside your department scope")
    if t.approval_status != "approved":
        raise HTTPException(status_code=409, detail="Only approved tasks can be progressed")
    if body.progress is not None:
        t.progress = body.progress
        if body.progress == 100 and not body.execution_status:
            t.execution_status = "completed"
        elif body.progress > 0 and t.execution_status == "not_started" and not body.execution_status:
            t.execution_status = "in_progress"
    if body.execution_status:
        t.execution_status = body.execution_status
        if body.execution_status == "completed":
            t.progress = 100
    if body.blocker_note is not None:
        t.blocker_note = body.blocker_note
    t.version += 1
    db.commit()
    sync = _sync_status_to_jira(db, ctx, t)
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "task.progress_updated", "task", t.id,
                 details={"progress": t.progress, "status": t.execution_status, "jira_sync": sync}, request_id=ctx.request_id)
    _, emps = lookup_maps(db, ctx.org_id)
    return {**ser_task(t, emps), "jira_sync": sync}


@router.patch("/tasks/{task_id}")
def edit_draft_task(task_id: int, body: DraftTaskEdit, ctx: Ctx = Depends(require("projects.propose")), db: Session = Depends(get_db)):
    """Edits are allowed directly only before approval. Pending publish requests are superseded."""
    t = get_owned(db, Task, task_id, ctx)
    if t.approval_status == "approved":
        raise HTTPException(status_code=409, detail="Approved tasks change through /tasks/{id}/change-request")
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(t, k, v)
    if "due_date" in changes:
        t.dates_confirmed = True
    if "estimated_effort_hours" in changes:
        t.effort_confirmed = True
    t.version += 1
    superseded = _supersede_publish(db, ctx, t.project_id)
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "task.draft_edited", "task", t.id, details={"fields": list(changes)})
    return {"ok": True, "superseded_approvals": superseded}


def _supersede_publish(db: Session, ctx: Ctx, project_id: int | None) -> list[int]:
    from app.approvals import supersede
    from app.execution import build_publish_payload
    out = []
    for a in db.scalars(select(Approval).where(Approval.org_id == ctx.org_id, Approval.action_type == "publish_tasks",
                                               Approval.target_id == project_id, Approval.status.in_(["pending", "approved"]))).all():
        overrides = {x["task_id"]: x["assignee_employee_id"] for x in a.payload["tasks"]}
        new = supersede(db, a, build_publish_payload(db, db.get(Project, project_id), overrides), ctx.user_id,
                        " (task edited — new approval required)")
        out.append(new.id)
    return out


@router.post("/tasks/{task_id}/change-request")
def change_request(task_id: int, body: TaskChangeIn, ctx: Ctx = Depends(require("tasks.read")), db: Session = Depends(get_db)):
    """Deadline / assignment changes on approved tasks always go through approval."""
    t = get_owned(db, Task, task_id, ctx)
    if not ({"tasks.update", "projects.propose"} & ctx.permissions) and t.assignee_id != ctx.employee_id:
        ctx.require("tasks.update")
    mp = db.scalar(select(ExternalMapping).where(ExternalMapping.org_id == ctx.org_id, ExternalMapping.local_type == "task",
                                                 ExternalMapping.local_id == t.id, ExternalMapping.provider == "jira"))
    created = []
    if body.due_date:
        calls = [{"tool": "jira.update_issue", "args": _norm("jira.update_issue", {"key": mp.external_id, "due_date": body.due_date.isoformat()})}] if mp else []
        a = create_approval(db, org_id=ctx.org_id, action_type="change_deadline",
                            title=f"Change deadline of {t.key} from {t.due_date} to {body.due_date}", summary=body.reason,
                            payload={"task_id": t.id, "old_due_date": str(t.due_date), "due_date": body.due_date.isoformat(), "tool_calls": calls},
                            target_type="task", target_id=t.id, department_id=t.department_id, requested_by=ctx.user_id)
        created.append(a.id)
    if body.assignee_employee_id:
        e = get_owned(db, EmployeeProfile, body.assignee_employee_id, ctx)
        calls = [{"tool": "slack.send_message", "args": _norm("slack.send_message", {
            "recipient_employee_id": e.id, "kind": "assignment", "dedupe_key": f"reassign:{t.id}:{e.id}",
            "text": f"You have been assigned task {t.key} \"{t.title}\" (due {t.due_date or 'TBD'})."})}]
        if mp:
            calls.append({"tool": "jira.update_issue", "args": _norm("jira.update_issue", {"key": mp.external_id, "assignee_employee_id": e.id})})
        a = create_approval(db, org_id=ctx.org_id, action_type="assign_task", title=f"Assign {t.key} to {e.full_name}",
                            summary=body.reason, payload={"task_id": t.id, "assignee_employee_id": e.id, "tool_calls": calls},
                            target_type="task", target_id=t.id, department_id=t.department_id, requested_by=ctx.user_id)
        created.append(a.id)
    if not created:
        raise HTTPException(status_code=422, detail="Nothing to change")
    db.commit()
    return {"approval_ids": created, "status": "pending_approval"}


@router.post("/tasks/{task_id}/dependencies")
def add_dependency(task_id: int, body: DependencyIn, ctx: Ctx = Depends(require("projects.propose")), db: Session = Depends(get_db)):
    t = get_owned(db, Task, task_id, ctx)
    other = get_owned(db, Task, body.depends_on_task_id, ctx)
    if t.id == other.id:
        raise HTTPException(status_code=422, detail="A task cannot depend on itself")
    edges = _edges(db, ctx.org_id)
    if (t.id, other.id) in edges:
        raise HTTPException(status_code=409, detail="Dependency already exists")
    if validation.would_create_cycle(edges, (t.id, other.id)):
        raise HTTPException(status_code=422, detail=f"Rejected: {t.key} → {other.key} would create a circular dependency")
    db.add(TaskDependency(task_id=t.id, depends_on_task_id=other.id))
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "task.dependency_added", "task", t.id, details={"depends_on": other.id})
    return {"ok": True}


@router.delete("/tasks/{task_id}/dependencies/{dep_task_id}")
def remove_dependency(task_id: int, dep_task_id: int, ctx: Ctx = Depends(require("projects.propose")), db: Session = Depends(get_db)):
    get_owned(db, Task, task_id, ctx)
    d = db.scalar(select(TaskDependency).where(TaskDependency.task_id == task_id, TaskDependency.depends_on_task_id == dep_task_id))
    if not d:
        raise HTTPException(status_code=404, detail="Not found")
    db.delete(d)
    db.commit()
    return {"ok": True}


@router.post("/projects/{project_id}/report")
def make_report(project_id: int, ctx: Ctx = Depends(require("reports.read")), db: Session = Depends(get_db)):
    p = get_owned(db, Project, project_id, ctx)
    rep = project_report(db, p, kind="on_demand")
    db.commit()
    return {"id": rep.id, "title": rep.title, "body": rep.body, "metrics": rep.metrics}


@router.get("/reports")
def reports(ctx: Ctx = Depends(require("reports.read")), db: Session = Depends(get_db)):
    rows = db.scalars(select(ProgressReport).where(ProgressReport.org_id == ctx.org_id).order_by(ProgressReport.id.desc()).limit(30)).all()
    return [{"id": r.id, "project_id": r.project_id, "kind": r.kind, "title": r.title, "body": r.body,
             "created_at": r.created_at.isoformat()} for r in rows]


