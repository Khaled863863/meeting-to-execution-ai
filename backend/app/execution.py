"""Approval decisions and execution (pipeline stages 12–14: external tool execution, follow-up
scheduling, reporting). All state transitions here are deterministic application logic."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.approvals import integrity_ok, is_expired, supersede
from app.config import get_settings
from app.integrations import gateway
from app.integrations.tools import REGISTRY
from app.models import (
    Approval, AutomationPolicy, EmployeeProfile, FollowUpSchedule, IntegrationConnection, Meeting, Membership,
    Notification, Project, Task, WorkflowRun, utcnow,
)
from app.observability.audit import record_audit
from app.rag import store
from app.reports import project_report


class ExecutionConflict(Exception):
    pass


def _norm(tool: str, args: dict) -> dict:
    return REGISTRY[tool].input_model.model_validate(args).model_dump(mode="json")


def _jira_key(db: Session, proj: Project) -> str:
    c = db.scalar(select(IntegrationConnection).where(IntegrationConnection.org_id == proj.org_id,
                                                      IntegrationConnection.provider == "jira"))
    return get_settings().jira_project_key if c and c.mode == "connected" else proj.key


def build_publish_payload(db: Session, proj: Project, overrides: dict[int, int | None] | None = None) -> dict:
    overrides = overrides or {}
    tasks = db.scalars(select(Task).where(Task.project_id == proj.id, Task.parent_task_id.is_(None)).order_by(Task.id)).all()
    subs: dict[int, list[Task]] = {}
    for s in db.scalars(select(Task).where(Task.project_id == proj.id, Task.parent_task_id.is_not(None))).all():
        subs.setdefault(s.parent_task_id, []).append(s)
    emps = {e.id: e for e in db.scalars(select(EmployeeProfile).where(EmployeeProfile.org_id == proj.org_id)).all()}
    items, calls, by_assignee = [], [], {}
    jkey = _jira_key(db, proj)
    for t in tasks:
        assignee = overrides.get(t.id, t.assignee_id or t.recommended_assignee_id)
        if assignee is not None and (assignee not in emps):
            raise ValueError("assignee must be an employee of this organization")
        items.append({"task_id": t.id, "key": t.key, "title": t.title, "assignee_employee_id": assignee,
                      "assignee_name": emps[assignee].full_name if assignee else None,
                      "due_date": t.due_date.isoformat() if t.due_date else None, "dates_confirmed": t.dates_confirmed,
                      "priority": t.priority, "explanation": t.assignment_explanation})
        desc = (f"{t.description}\n\nObjective: {t.objective}\n\nAcceptance criteria:\n"
                + "\n".join(f"- {a}" for a in t.acceptance_criteria)
                + ("\n\nSubtasks:\n" + "\n".join(f"- {s.title}" for s in subs.get(t.id, [])) if subs.get(t.id) else "")
                + f"\n\nSource: meeting #{proj.source_meeting_id}, segments "
                + ", ".join(str(r.get("segment")) for r in t.source_refs[:5])
                + f"\nDates {'confirmed in meeting' if t.dates_confirmed else 'PROPOSED (not confirmed)'}. Local task {t.key}.")
        calls.append({"tool": "jira.create_issue", "args": _norm("jira.create_issue", {
            "project_key": jkey, "summary": f"[{t.key}] {t.title}"[:255], "description": desc[:8000],
            "assignee_employee_id": assignee, "due_date": t.due_date.isoformat() if t.due_date else None,
            "labels": ["m2e", proj.key.lower()], "local_task_id": t.id})})
        if assignee:
            by_assignee.setdefault(assignee, []).append(t)
    for emp_id, ts in by_assignee.items():
        lines = "\n".join(f"• {t.key} {t.title} (due {t.due_date or 'TBD'})" for t in ts)
        digest = hashlib.sha256(",".join(str(t.id) for t in ts).encode()).hexdigest()[:10]
        calls.append({"tool": "slack.send_message", "args": _norm("slack.send_message", {
            "recipient_employee_id": emp_id, "kind": "assignment", "dedupe_key": f"assign:{proj.id}:{emp_id}:{digest}",
            "text": f"You have been assigned {len(ts)} approved task(s) in project {proj.key} \"{proj.title}\":\n{lines}"})})
    calls.append({"tool": "slack.send_message", "args": _norm("slack.send_message", {
        "channel": "#projects", "kind": "summary", "dedupe_key": f"publish:{proj.id}",
        "text": f"Project {proj.key} \"{proj.title}\" was approved: {len(items)} task(s) published to Jira."})})
    return {"project_id": proj.id, "project_key": proj.key, "tasks": items, "tool_calls": calls}


def _stage(db: Session, run_id: int | None, name: str, status: str, **extra) -> None:
    if not run_id:
        return
    run = db.get(WorkflowRun, run_id)
    if run:
        run.stages = {**(run.stages or {}), name: {**(run.stages or {}).get(name, {}), "status": status,
                                                    "finished_at": utcnow().isoformat(), **extra}}
        run.current_stage = name
        flag_modified(run, "stages")


def edit_publish_assignee(db: Session, ctx, a: Approval, task_id: int, assignee_id: int | None) -> Approval:
    if a.status not in ("pending", "approved") or a.action_type != "publish_tasks":
        raise ExecutionConflict("only pending/approved publish requests can be edited")
    proj = db.get(Project, a.payload["project_id"])
    overrides = {t["task_id"]: t["assignee_employee_id"] for t in a.payload["tasks"]}
    if task_id not in overrides:
        raise ExecutionConflict("task is not part of this request")
    overrides[task_id] = assignee_id
    new_payload = build_publish_payload(db, proj, overrides)
    new = supersede(db, a, new_payload, ctx.user_id, " (edited: assignment changed — new approval required)")
    record_audit(db, ctx.org_id, ctx.user_id, "approval.payload_changed", "approval", a.id, details={"new_approval": new.id, "task_id": task_id})
    return new


def decide(db: Session, ctx, a: Approval, decision: str, note: str = "") -> Approval:
    from app.security.rbac import can_decide_approval
    ok, why = can_decide_approval(ctx, a)
    if not ok:
        from app.observability.audit import record_security_event
        record_security_event(db, ctx.org_id, ctx.user_id, "approval_unauthorized", "high",
                              f"User attempted to {decision} approval #{a.id} without authority: {why}",
                              {"approval_id": a.id, "reason": why}, ctx.request_id)
        raise PermissionError(why)
    if a.status != "pending":
        raise ExecutionConflict(f"approval is already {a.status}")
    if is_expired(a):
        a.status = "expired"
        db.commit()
        raise ExecutionConflict("approval request has expired")
    if not integrity_ok(a):
        raise ExecutionConflict("payload integrity check failed")
    a.status = "approved" if decision == "approve" else "rejected"
    a.decided_by, a.decided_at, a.decision_note = ctx.user_id, utcnow(), note[:1000]
    record_audit(db, ctx.org_id, ctx.user_id, f"approval.{a.status}", "approval", a.id,
                 details={"action_type": a.action_type, "payload_hash": a.payload_hash}, request_id=ctx.request_id,
                 workflow_run_id=a.workflow_run_id)
    if a.status == "rejected":
        _on_reject(db, a)
        db.commit()
        return a
    db.commit()
    execute(db, gateway.Actor.from_ctx(ctx, origin="user"), a)
    return a


def _on_reject(db: Session, a: Approval) -> None:
    if a.action_type in ("approve_project", "publish_tasks") and a.target_id:
        proj = db.get(Project, a.target_id)
        if proj and a.action_type == "approve_project":
            proj.status = "rejected"
            for t in db.scalars(select(Task).where(Task.project_id == proj.id)).all():
                t.approval_status = "rejected"
        elif proj:
            for t in db.scalars(select(Task).where(Task.project_id == proj.id, Task.approval_status == "pending")).all():
                t.approval_status = "rejected"


def execute(db: Session, actor: gateway.Actor, a: Approval) -> dict:
    if a.status not in ("approved", "failed"):
        raise ExecutionConflict(f"cannot execute approval in status {a.status}")
    if not integrity_ok(a):
        raise ExecutionConflict("payload integrity check failed")
    if a.action_type == "approve_project":
        proj = db.get(Project, a.payload["project_id"])
        proj.status = "approved"
        store.index_record(db, proj.org_id, "project", proj.id, f"Project {proj.key}: {proj.title}",
                           f"{proj.title}. {proj.background} Objectives: {'; '.join(proj.objectives)}. Status: approved.",
                           meeting_id=proj.source_meeting_id, department_id=proj.department_id, source_date=proj.start_date)
        a.status, a.executed_at, a.execution_result = "executed", utcnow(), {"project_status": "approved"}
        record_audit(db, a.org_id, actor.user_id, "project.approved", "project", proj.id, workflow_run_id=a.workflow_run_id)
        db.commit()
        return a.execution_result
    if a.action_type == "publish_tasks":
        proj = db.get(Project, a.payload["project_id"])
        if proj.status not in ("approved", "active"):
            a.status = "approved"
            db.commit()
            raise ExecutionConflict("the project proposal must be approved before its tasks can be published")
        return _execute_tool_calls(db, actor, a, proj)
    if a.action_type in ("assign_task", "change_deadline", "slack.send_message", "share_meeting_summary", "jira.update_issue"):
        t = db.get(Task, a.payload.get("task_id")) if a.payload.get("task_id") else None
        if t and t.org_id != a.org_id:
            raise ExecutionConflict("task does not belong to this organization")
        if a.action_type == "assign_task" and t:
            t.assignee_id = a.payload["assignee_employee_id"]
        if a.action_type == "change_deadline" and t:
            from datetime import date
            t.due_date, t.dates_confirmed = date.fromisoformat(a.payload["due_date"]), True
        return _execute_tool_calls(db, actor, a, None)
    if a.action_type == "delete_record" and a.payload.get("record_type") == "meeting":
        from sqlalchemy import delete as sa_delete

        from app.models import KnowledgeChunk
        m = db.get(Meeting, a.payload["record_id"])
        if m and m.org_id == a.org_id:
            db.execute(sa_delete(KnowledgeChunk).where(KnowledgeChunk.org_id == a.org_id, KnowledgeChunk.meeting_id == m.id))
            db.delete(m)
        a.status, a.executed_at, a.execution_result = "executed", utcnow(), {"deleted": a.payload}
        record_audit(db, a.org_id, actor.user_id, "record.deleted", "meeting", a.payload["record_id"])
        db.commit()
        return a.execution_result
    raise ExecutionConflict(f"unsupported action {a.action_type}")


def _execute_tool_calls(db: Session, actor: gateway.Actor, a: Approval, proj: Project | None) -> dict:
    a.status = "executing"
    db.commit()
    results, failures = [], []
    for call in a.payload.get("tool_calls", []):
        try:
            r = gateway.invoke(db, actor, call["tool"], call["args"], approval_id=a.id)
            results.append({"tool": call["tool"], "ok": True, "simulated": r.simulated,
                            "duplicate_prevented": r.duplicate_prevented,
                            "ref": r.data.get("key") or r.data.get("message_id") if isinstance(r.data, dict) else None})
            if call["tool"] == "jira.create_issue":
                t = db.get(Task, call["args"]["local_task_id"])
                if t and t.org_id == a.org_id:
                    t.approval_status = "approved"
                    t.assignee_id = call["args"].get("assignee_employee_id")
                    for sub in db.scalars(select(Task).where(Task.parent_task_id == t.id)).all():
                        sub.approval_status, sub.assignee_id = "approved", t.assignee_id
            db.commit()
        except (gateway.ToolDenied, gateway.ToolFailed) as e:
            db.rollback()
            failures.append({"tool": call["tool"], "error": getattr(e, "reason", str(e))})
    a = db.get(Approval, a.id)
    a.execution_result = {"results": results, "failures": failures,
                          "simulated": any(r["simulated"] for r in results)}
    if failures:
        a.status = "failed"
        _stage(db, a.workflow_run_id, "execute_tools", "failed", error=f"{len(failures)} tool call(s) failed — retry is idempotent")
        db.commit()
        return a.execution_result
    a.status, a.executed_at = "executed", utcnow()
    _stage(db, a.workflow_run_id, "execute_tools", "completed")
    if proj:
        proj.status = "active"
        tasks = db.scalars(select(Task).where(Task.project_id == proj.id)).all()
        for t in tasks:
            store.index_record(db, proj.org_id, "task", t.id, f"Task {t.key}: {t.title}",
                               f"{t.title}. {t.description} Status: {t.execution_status}. Due: {t.due_date}.",
                               meeting_id=proj.source_meeting_id, department_id=t.department_id)
        schedule_followups(db, proj)
        _stage(db, a.workflow_run_id, "schedule_followups", "completed")
        rep = project_report(db, proj, kind="kickoff")
        _stage(db, a.workflow_run_id, "report", "completed", report_id=rep.id)
        _notify_assignees(db, proj, tasks)
        if a.workflow_run_id:
            run = db.get(WorkflowRun, a.workflow_run_id)
            run.status = "synchronized"
            m = db.get(Meeting, run.meeting_id)
            if m:
                m.status = "synchronized"
    record_audit(db, a.org_id, actor.user_id, "approval.executed", "approval", a.id,
                 details={"tool_calls": len(results), "simulated": a.execution_result["simulated"]},
                 workflow_run_id=a.workflow_run_id)
    db.commit()
    return a.execution_result


def _policy(db: Session, org_id: int, key: str) -> AutomationPolicy | None:
    return db.scalar(select(AutomationPolicy).where(AutomationPolicy.org_id == org_id, AutomationPolicy.key == key))


def schedule_followups(db: Session, proj: Project) -> None:
    pol = _policy(db, proj.org_id, "auto_internal_reminders")
    freq = (pol.config or {}).get("frequency_days", 2) if pol else 2
    now = utcnow()
    for t in db.scalars(select(Task).where(Task.project_id == proj.id, Task.parent_task_id.is_(None))).all():
        if db.scalar(select(FollowUpSchedule.id).where(FollowUpSchedule.task_id == t.id)):
            continue
        first = now + timedelta(days=1)
        if t.due_date:
            first = max(first, datetime.combine(t.due_date, datetime.min.time()) - timedelta(days=3))
        db.add(FollowUpSchedule(org_id=proj.org_id, project_id=proj.id, task_id=t.id, kind="task_reminder",
                                frequency_days=freq, next_run_at=first))
    if not db.scalar(select(FollowUpSchedule.id).where(FollowUpSchedule.project_id == proj.id, FollowUpSchedule.kind == "weekly_report")):
        db.add(FollowUpSchedule(org_id=proj.org_id, project_id=proj.id, kind="weekly_report", frequency_days=7,
                                next_run_at=now + timedelta(days=7)))
        db.add(FollowUpSchedule(org_id=proj.org_id, project_id=proj.id, kind="project_checkin", frequency_days=14,
                                next_run_at=now + timedelta(days=14)))


def _notify_assignees(db: Session, proj: Project, tasks: list[Task]) -> None:
    users = {m.employee_id: m.user_id for m in db.scalars(select(Membership).where(Membership.org_id == proj.org_id)).all() if m.employee_id}
    for t in tasks:
        if t.assignee_id and t.parent_task_id is None:
            key = f"assignment:{t.id}:{t.assignee_id}"
            if not db.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
                db.add(Notification(org_id=proj.org_id, user_id=users.get(t.assignee_id), employee_id=t.assignee_id,
                                    kind="assignment", title=f"New task {t.key}: {t.title}",
                                    body=f"Due {t.due_date or 'TBD'}. Project {proj.key}.", link=f"/projects/{proj.id}",
                                    dedupe_key=key))
