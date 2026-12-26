from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import (
    approval_visible,
    get_owned,
    hidden_project_ids,
    hidden_task_ids,
    ser_approval,
)
from app.db import get_db
from app.execution import ExecutionConflict, decide, edit_publish_assignee, execute
from app.integrations import gateway
from app.models import Approval, User, utcnow
from app.security.auth import Ctx, require
from app.security.rbac import can_decide_approval

router = APIRouter(prefix="/approvals", tags=["approvals"])


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: str = Field(default="", max_length=1000)
    payload_hash: str | None = Field(default=None, max_length=64)  # what the approver saw


class AssignEditIn(BaseModel):
    task_id: int
    assignee_employee_id: int | None = None


def _users(db: Session, org_id: int) -> dict:
    from app.models import Membership
    return {u.id: u.name for u in db.scalars(select(User).join(Membership, Membership.user_id == User.id)
                                             .where(Membership.org_id == org_id)).all()}


@router.get("")
def list_approvals(status: str | None = None, ctx: Ctx = Depends(require("approvals.read")), db: Session = Depends(get_db)):
    q = select(Approval).where(Approval.org_id == ctx.org_id)
    if status:
        q = q.where(Approval.status == status)
    users = _users(db, ctx.org_id)
    hp = hidden_project_ids(db, ctx)
    ht = hidden_task_ids(db, ctx, hp)
    out = []
    for a in db.scalars(q.order_by(Approval.id.desc()).limit(200)).all():
        if not approval_visible(a, hp, ht):
            continue
        if a.status == "pending" and a.expires_at < utcnow():
            a.status = "expired"
        d = ser_approval(a, users)
        d["can_decide"] = can_decide_approval(ctx, a)[0] and a.status == "pending"
        out.append(d)
    db.commit()
    return out


@router.get("/{approval_id}")
def get_approval(approval_id: int, ctx: Ctx = Depends(require("approvals.read")), db: Session = Depends(get_db)):
    a = get_owned(db, Approval, approval_id, ctx)
    d = ser_approval(a, _users(db, ctx.org_id))
    d["can_decide"] = can_decide_approval(ctx, a)[0] and a.status == "pending"
    return d


@router.post("/{approval_id}/decide")
def decide_approval(approval_id: int, body: DecisionIn, ctx: Ctx = Depends(require("approvals.read")),
                    db: Session = Depends(get_db)):
    a = get_owned(db, Approval, approval_id, ctx)
    if body.payload_hash and body.payload_hash != a.payload_hash:
        raise HTTPException(status_code=409, detail="The request changed since you viewed it; review it again")
    try:
        decide(db, ctx, a, body.decision, body.note)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=f"Not authorized to decide this request: {e}")
    except ExecutionConflict as e:
        db.rollback()
        a = db.get(Approval, approval_id)
        if a.status == "approved":  # decided, but execution precondition not met yet
            return {**ser_approval(a, _users(db, ctx.org_id)), "warning": str(e)}
        raise HTTPException(status_code=409, detail=str(e))
    db.refresh(a)
    return ser_approval(a, _users(db, ctx.org_id))


@router.post("/{approval_id}/execute")
def retry_execution(approval_id: int, ctx: Ctx = Depends(require("approvals.decide")), db: Session = Depends(get_db)):
    """Retry an approved-but-not-executed or partially failed execution (idempotent)."""
    a = get_owned(db, Approval, approval_id, ctx)
    ok, why = can_decide_approval(ctx, a)
    if not ok:
        raise HTTPException(status_code=403, detail=why)
    try:
        res = execute(db, gateway.Actor.from_ctx(ctx), a)
    except ExecutionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"status": db.get(Approval, a.id).status, "result": res}


@router.post("/{approval_id}/edit-assignment")
def edit_assignment(approval_id: int, body: AssignEditIn, ctx: Ctx = Depends(require("tasks.assign")),
                    db: Session = Depends(get_db)):
    a = get_owned(db, Approval, approval_id, ctx)
    ok, why = can_decide_approval(ctx, a)
    if not ok:
        raise HTTPException(status_code=403, detail=why)
    try:
        new = edit_publish_assignee(db, ctx, a, body.task_id, body.assignee_employee_id)
    except (ExecutionConflict, ValueError) as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return ser_approval(new, _users(db, ctx.org_id))
