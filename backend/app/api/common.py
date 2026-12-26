"""Shared API helpers: org-scoped fetches (no IDOR) and serializers."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Approval,
    Department,
    EmployeeProfile,
    ExtractedItem,
    Meeting,
    MeetingParticipant,
    Project,
    Task,
)
from app.security.rbac import can_view_meeting


def get_owned(db: Session, model, obj_id: int, ctx):
    """Fetch by id within the caller's organization; other orgs' rows look exactly like missing rows.
    Projects, tasks and approvals generated from a meeting the caller may not view (e.g. restricted) look missing too."""
    obj = db.get(model, obj_id)
    if obj is None or getattr(obj, "org_id", None) != ctx.org_id:
        raise HTTPException(status_code=404, detail="Not found")
    if model in (Project, Task, Approval):
        hp = hidden_project_ids(db, ctx)
        if hp and (
            (model is Project and obj.id in hp)
            or (model is Task and obj.project_id in hp)
            or (model is Approval and not approval_visible(obj, hp, hidden_task_ids(db, ctx, hp)))
        ):
            raise HTTPException(status_code=404, detail="Not found")
    return obj


def hidden_project_ids(db: Session, ctx) -> set[int]:
    """Projects whose source meeting the caller may not view. They inherit the meeting's confidentiality, so they
    are left out of every listing and fetch (rule: no admin bypass for restricted meetings)."""
    rows = db.execute(select(Project.id, Project.source_meeting_id).where(
        Project.org_id == ctx.org_id, Project.source_meeting_id.is_not(None))).all()
    if not rows:
        return set()
    from app.rag.retrieve import (
        accessible_ids,  # local import: rag depends on models/rbac only
    )
    allowed = accessible_ids(db, ctx)[0]
    return {pid for pid, mid in rows if mid not in allowed}


def hidden_task_ids(db: Session, ctx, hidden_projects: set[int] | None = None) -> set[int]:
    hp = hidden_project_ids(db, ctx) if hidden_projects is None else hidden_projects
    if not hp:
        return set()
    return set(db.scalars(select(Task.id).where(Task.org_id == ctx.org_id, Task.project_id.in_(hp))).all())


def approval_visible(a: Approval, hidden_projects: set[int], hidden_tasks: set[int]) -> bool:
    if a.target_type == "project":
        return a.target_id not in hidden_projects
    if a.target_type == "task":
        return a.target_id not in hidden_tasks
    return True


def participant_ids(db: Session, meeting_id: int) -> set[int]:
    return {u for u in db.scalars(select(MeetingParticipant.user_id).where(MeetingParticipant.meeting_id == meeting_id)) if u}


def get_meeting(db: Session, meeting_id: int, ctx) -> Meeting:
    m = get_owned(db, Meeting, meeting_id, ctx)
    if not can_view_meeting(ctx, m, participant_ids(db, m.id)):
        from app.observability.audit import record_security_event
        record_security_event(db, ctx.org_id, ctx.user_id, "confidential_access_denied", "medium",
                              f"Denied access to meeting #{m.id} ({m.confidentiality})", {"meeting_id": m.id},
                              ctx.request_id)
        raise HTTPException(status_code=404, detail="Not found")
    return m


def visible_meeting_ids(db: Session, ctx) -> set[int]:
    from app.rag.retrieve import accessible_ids
    return accessible_ids(db, ctx)[0]


def d_date(v):
    return v.isoformat() if v else None


def ser_meeting(m: Meeting, depts: dict | None = None) -> dict:
    return {"id": m.id, "title": m.title, "description": m.description, "meeting_date": d_date(m.meeting_date),
            "department_id": m.department_id, "department": (depts or {}).get(m.department_id),
            "confidentiality": m.confidentiality, "language": m.language, "status": m.status,
            "source_type": m.source_type, "is_archived": m.is_archived, "organizer_user_id": m.organizer_user_id,
            "created_at": m.created_at.isoformat()}


def ser_item(i: ExtractedItem) -> dict:
    return {"id": i.id, "category": i.category, "statement_type": i.statement_type, "text": i.edited_text or i.text,
            "original_text": i.text, "speaker_label": i.speaker_label, "owner_hint": i.owner_hint, "due_hint": i.due_hint,
            "confidence": i.confidence, "source_refs": i.source_refs, "review_status": i.review_status}


def ser_task(t: Task, emps: dict | None = None) -> dict:
    emps = emps or {}
    return {"id": t.id, "key": t.key, "project_id": t.project_id, "parent_task_id": t.parent_task_id,
            "milestone_id": t.milestone_id, "title": t.title, "description": t.description, "objective": t.objective,
            "assignee_id": t.assignee_id, "assignee": emps.get(t.assignee_id),
            "recommended_assignee_id": t.recommended_assignee_id, "recommended_assignee": emps.get(t.recommended_assignee_id),
            "department_id": t.department_id, "recommended_department_id": t.recommended_department_id,
            "assignment_explanation": t.assignment_explanation, "assignment_candidates": t.assignment_candidates,
            "priority": t.priority, "estimated_effort_hours": t.estimated_effort_hours, "effort_confirmed": t.effort_confirmed,
            "start_date": d_date(t.start_date), "due_date": d_date(t.due_date), "dates_confirmed": t.dates_confirmed,
            "acceptance_criteria": t.acceptance_criteria, "success_indicators": t.success_indicators,
            "source_refs": t.source_refs, "confidence": t.confidence, "approval_status": t.approval_status,
            "execution_status": t.execution_status, "progress": t.progress, "blocker_note": t.blocker_note,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None}


def ser_project(p: Project, depts: dict | None = None, emps: dict | None = None) -> dict:
    return {"id": p.id, "key": p.key, "title": p.title, "background": p.background,
            "problem_statement": p.problem_statement, "objectives": p.objectives, "expected_outcomes": p.expected_outcomes,
            "scope": p.scope, "resources": p.resources, "dependencies": p.dependencies, "risks": p.risks,
            "success_criteria": p.success_criteria, "start_date": d_date(p.start_date), "end_date": d_date(p.end_date),
            "timeline_confirmed": p.timeline_confirmed, "department_id": p.department_id,
            "department": (depts or {}).get(p.department_id), "owner_employee_id": p.owner_employee_id,
            "owner": (emps or {}).get(p.owner_employee_id), "status": p.status, "source_meeting_id": p.source_meeting_id,
            "source_refs": p.source_refs, "related_projects": p.related_projects, "confidence": p.confidence,
            "generated_by": p.generated_by, "created_at": p.created_at.isoformat(),
            "milestones": [{"id": m.id, "title": m.title, "due_date": d_date(m.due_date), "status": m.status, "order": m.order}
                           for m in p.milestones]}


def ser_approval(a: Approval, users: dict | None = None) -> dict:
    return {"id": a.id, "action_type": a.action_type, "title": a.title, "summary": a.summary, "payload": a.payload,
            "payload_hash": a.payload_hash, "target_type": a.target_type, "target_id": a.target_id,
            "required_permission": a.required_permission, "department_id": a.department_id, "evidence": a.evidence,
            "risk_level": a.risk_level, "status": a.status, "requested_by": (users or {}).get(a.requested_by),
            "decided_by": (users or {}).get(a.decided_by), "decided_at": a.decided_at.isoformat() if a.decided_at else None,
            "decision_note": a.decision_note, "expires_at": a.expires_at.isoformat(),
            "executed_at": a.executed_at.isoformat() if a.executed_at else None, "execution_result": a.execution_result,
            "superseded_by": a.superseded_by, "workflow_run_id": a.workflow_run_id, "created_at": a.created_at.isoformat()}


def lookup_maps(db: Session, org_id: int) -> tuple[dict, dict]:
    depts = {d.id: d.name for d in db.scalars(select(Department).where(Department.org_id == org_id)).all()}
    emps = {e.id: e.full_name for e in db.scalars(select(EmployeeProfile).where(EmployeeProfile.org_id == org_id)).all()}
    return depts, emps


