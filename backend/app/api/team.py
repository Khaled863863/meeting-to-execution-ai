from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import hidden_project_ids
from app.db import get_db
from app.integrations import gateway
from app.models import Task
from app.security.auth import Ctx, require

router = APIRouter(tags=["team"])


@router.get("/team")
def team(ctx: Ctx = Depends(require("team.read")), db: Session = Depends(get_db)):
    """Employee directory via the HR adapter (work-relevant fields only). Users without HR-tool permission
    see names/roles/departments only."""
    actor = gateway.Actor.from_ctx(ctx)
    hr_ok = "tools.hr.read" in ctx.permissions
    sys = gateway.system_actor(ctx.org_id, origin="directory")
    try:
        emps = gateway.invoke(db, actor if hr_ok else sys, "hr.list_employees", {}).data
        depts = gateway.invoke(db, actor if hr_ok else sys, "hr.get_departments", {}).data
        workload = gateway.invoke(db, actor if hr_ok else sys, "hr.get_workload", {}).data if hr_ok else {}
    except gateway.ToolFailed as e:
        raise HTTPException(status_code=503, detail=f"HR integration unavailable: {e}")
    tasks = db.scalars(select(Task).where(Task.org_id == ctx.org_id, Task.assignee_id.is_not(None),
                                          Task.parent_task_id.is_(None))).all()
    hidden = hidden_project_ids(db, ctx)
    by_emp = defaultdict(list)
    for t in tasks:
        if t.project_id in hidden:
            continue
        by_emp[t.assignee_id].append({"id": t.id, "key": t.key, "title": t.title, "status": t.execution_status,
                                      "due_date": t.due_date.isoformat() if t.due_date else None, "project_id": t.project_id})
    out = []
    for e in emps:
        rec = {"id": e["id"], "full_name": e["full_name"], "job_title": e["job_title"], "department_id": e["department_id"],
               "is_manager": e.get("is_manager", False)}
        if hr_ok:
            open_tasks = [t for t in by_emp.get(e["id"], []) if t["status"] not in ("completed", "cancelled")]
            cap = e.get("capacity_hours_per_week")
            rec.update(skills=e.get("skills", []), responsibilities=e.get("responsibilities", []),
                       capacity_hours_per_week=cap, open_hours=workload.get(str(e["id"])),
                       utilization=round(workload.get(str(e["id"]), 0) / (cap * 2) * 100) if cap else None,
                       tasks=by_emp.get(e["id"], []), open_tasks=len(open_tasks))
        out.append(rec)
    return {"employees": out, "departments": depts, "detail_level": "full" if hr_ok else "directory",
            "source": "HR adapter (demo mode: fictional records)"}


@router.get("/departments")
def departments(ctx: Ctx = Depends(require("team.read")), db: Session = Depends(get_db)):
    return gateway.invoke(db, gateway.system_actor(ctx.org_id, origin="directory"), "hr.get_departments", {}).data
