from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Membership, Organization, User, utcnow
from app.observability.audit import record_audit, record_security_event
from app.security.auth import (
    Ctx, clear_session_cookies, create_session, get_ctx, hash_password, request_id_of, set_session_cookies, verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
_DUMMY_HASH = hash_password("timing-equalizer")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=200)
    org_slug: str | None = Field(default=None, max_length=80)


class SwitchOrgIn(BaseModel):
    org_id: int


def _me(db: Session, ctx: Ctx) -> dict:
    orgs = db.execute(select(Organization.id, Organization.name, Organization.slug)
                      .join(Membership, Membership.org_id == Organization.id)
                      .where(Membership.user_id == ctx.user_id)).all()
    return {"user": {"id": ctx.user.id, "email": ctx.user.email, "name": ctx.user.name, "locale": ctx.user.locale},
            "org": {"id": ctx.org.id, "name": ctx.org.name, "slug": ctx.org.slug},
            "role": ctx.role_key, "department_id": ctx.department_id, "employee_id": ctx.employee_id,
            "permissions": sorted(ctx.permissions), "orgs": [{"id": o.id, "name": o.name, "slug": o.slug} for o in orgs],
            "session_expires_at": ctx.session.expires_at.isoformat()}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        record_security_event(db, None, user.id if user else None, "login_failed", "low", "Failed login attempt",
                              {"email_domain": body.email.split("@")[-1][:60]}, request_id_of(request))
        raise HTTPException(status_code=401, detail="Invalid email or password")
    q = select(Membership).where(Membership.user_id == user.id)
    if body.org_slug:
        q = q.join(Organization, Organization.id == Membership.org_id).where(Organization.slug == body.org_slug)
    mem = db.scalars(q.order_by(Membership.id)).first()
    if not mem:
        raise HTTPException(status_code=403, detail="No organization membership")
    token, s = create_session(db, user, mem.org_id, request.client.host if request.client else "",
                              request.headers.get("user-agent", ""))
    set_session_cookies(response, token, s.csrf_token)
    record_audit(db, mem.org_id, user.id, "auth.login", "user", user.id, request_id=request_id_of(request))
    return {"ok": True, "csrf_token": s.csrf_token}


@router.post("/logout")
def logout(response: Response, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    s = db.merge(ctx.session)
    s.revoked_at = utcnow()
    db.commit()
    clear_session_cookies(response)
    record_audit(db, ctx.org_id, ctx.user_id, "auth.logout", "user", ctx.user_id, request_id=ctx.request_id)
    return {"ok": True}


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    return _me(db, ctx)


@router.post("/switch-org")
def switch_org(body: SwitchOrgIn, request: Request, response: Response, ctx: Ctx = Depends(get_ctx),
               db: Session = Depends(get_db)):
    mem = db.scalar(select(Membership).where(Membership.user_id == ctx.user_id, Membership.org_id == body.org_id))
    if not mem:
        record_security_event(db, ctx.org_id, ctx.user_id, "cross_org_switch_denied", "high",
                              "Attempt to switch to an organization without membership", {"target_org": body.org_id},
                              ctx.request_id)
        raise HTTPException(status_code=403, detail="No membership in that organization")
    s = db.merge(ctx.session)
    s.revoked_at = utcnow()
    db.commit()
    token, ns = create_session(db, ctx.user, body.org_id, request.client.host if request.client else "",
                               request.headers.get("user-agent", ""))
    set_session_cookies(response, token, ns.csrf_token)
    return {"ok": True, "csrf_token": ns.csrf_token}
