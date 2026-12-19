"""Deterministic progress reports (counts come from the database, never from a model)."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EmployeeProfile, Milestone, ProgressReport, Project, Task


def project_metrics(db: Session, proj: Project, today: date | None = None) -> dict:
    today = today or date.today()
    tasks = db.scalars(select(Task).where(Task.project_id == proj.id, Task.parent_task_id.is_(None))).all()
    st = Counter(t.execution_status for t in tasks)
    total = len(tasks)
    done = st.get("completed", 0)
    overdue = [t for t in tasks if t.due_date and t.due_date < today and t.execution_status not in ("completed", "cancelled")]
    upcoming = sorted([t for t in tasks if t.due_date and today <= t.due_date <= today + timedelta(days=14)
                       and t.execution_status != "completed"], key=lambda t: t.due_date)
    avg_progress = round(sum(t.progress for t in tasks) / total, 1) if total else 0
    ms = db.scalars(select(Milestone).where(Milestone.project_id == proj.id).order_by(Milestone.order)).all()
    return {"total": total, "by_status": dict(st), "completed": done,
            "completion_rate": round(done / total * 100, 1) if total else 0.0, "avg_progress": avg_progress,
            "overdue": [{"key": t.key, "title": t.title, "due_date": t.due_date.isoformat()} for t in overdue],
            "blocked": [{"key": t.key, "title": t.title, "note": t.blocker_note} for t in tasks if t.execution_status == "blocked"],
            "upcoming": [{"key": t.key, "title": t.title, "due_date": t.due_date.isoformat()} for t in upcoming[:8]],
            "milestones": [{"title": m.title, "due_date": m.due_date.isoformat() if m.due_date else None, "status": m.status} for m in ms]}


def project_report(db: Session, proj: Project, kind: str = "weekly") -> ProgressReport:
    m = project_metrics(db, proj)
    owners = {e.id: e.full_name for e in db.scalars(select(EmployeeProfile).where(EmployeeProfile.org_id == proj.org_id)).all()}
    lines = [f"{'Kickoff' if kind == 'kickoff' else 'Weekly progress'} report — {proj.key} {proj.title}",
             f"Status: {proj.status}. Tasks: {m['total']} | completed {m['completed']} ({m['completion_rate']}%) | "
             f"average progress {m['avg_progress']}%.",
             "By status: " + ", ".join(f"{k}: {v}" for k, v in sorted(m["by_status"].items()))]
    if m["overdue"]:
        lines.append("Overdue: " + "; ".join(f"{o['key']} (due {o['due_date']})" for o in m["overdue"]))
    if m["blocked"]:
        lines.append("Blocked: " + "; ".join(f"{b['key']} — {b['note'] or 'no note'}" for b in m["blocked"]))
    if m["upcoming"]:
        lines.append("Upcoming deadlines (14 days): " + "; ".join(f"{u['key']} {u['due_date']}" for u in m["upcoming"]))
    tasks = db.scalars(select(Task).where(Task.project_id == proj.id, Task.parent_task_id.is_(None))).all()
    lines.append("Owners: " + "; ".join(f"{t.key} → {owners.get(t.assignee_id, 'unassigned')}" for t in tasks))
    lines.append("Generated deterministically from task records (no AI-generated figures).")
    rep = ProgressReport(org_id=proj.org_id, project_id=proj.id, kind=kind, title=lines[0], body="\n".join(lines), metrics=m)
    db.add(rep)
    db.flush()
    return rep
