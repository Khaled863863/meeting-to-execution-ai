"""Session authentication: opaque random tokens (only SHA-256 stored), httpOnly cookies, CSRF
double-submit, expiry and revocation. The request context is derived server-side only."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

import bcrypt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import AuthSession, Membership, Organization, User, utcnow
from app.security.rbac import ROLES

SESSION_COOKIE = "m2e_session"
CSRF_COOKIE = "m2e_csrf"
CSRF_HEADER = "x-csrf-token"


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(rounds=10)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Ctx:
    user: User
    org: Organization
    membership: Membership
    session: AuthSession
    request_id: str
    ip: str = ""
    permissions: set[str] = field(default_factory=set)

    @property
    def user_id(self) -> int:
        return self.user.id

    @property
    def org_id(self) -> int:
        return self.org.id

    @property
    def role_key(self) -> str:
        return self.membership.role.key

    @property
    def department_id(self) -> int | None:
        return self.membership.department_id

    @property
    def employee_id(self) -> int | None:
        return self.membership.employee_id

    def require(self, perm: str) -> None:
        if perm not in self.permissions:
            from app.observability.audit import record_security_event
            record_security_event(
                None, self.org_id, self.user_id, "permission_denied", "low",
                f"Missing permission {perm}", {"permission": perm, "role": self.role_key}, self.request_id)
            raise HTTPException(status_code=403, detail=f"Permission denied: {perm}")


def create_session(db: Session, user: User, org_id: int, ip: str, ua: str) -> tuple[str, AuthSession]:
    token = secrets.token_urlsafe(32)
    s = AuthSession(
        token_hash=_hash_token(token), csrf_token=secrets.token_urlsafe(24), user_id=user.id, org_id=org_id,
        expires_at=utcnow() + timedelta(minutes=get_settings().session_ttl_minutes), ip=ip[:64], user_agent=ua[:255])
    db.add(s)
    db.commit()
    return token, s


def set_session_cookies(response, token: str, csrf: str) -> None:
    st = get_settings()
    max_age = st.session_ttl_minutes * 60
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=st.cookie_secure,
                        samesite=st.cookie_samesite, path="/")
    # readable by JS on purpose: double-submit CSRF token (not an auth credential on its own)
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=st.cookie_secure,
                        samesite=st.cookie_samesite, path="/")


def clear_session_cookies(response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def load_session(db: Session, token: str | None) -> AuthSession | None:
    if not token:
        return None
    s = db.scalar(select(AuthSession).where(AuthSession.token_hash == _hash_token(token)))
    if not s or s.revoked_at is not None or s.expires_at < utcnow():
        return None
    return s


def request_id_of(request: Request) -> str:
    return getattr(request.state, "request_id", "") or uuid.uuid4().hex[:16]


def get_ctx(request: Request, db: Session = Depends(get_db)) -> Ctx:
    s = load_session(db, request.cookies.get(SESSION_COOKIE))
    if not s:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = db.get(User, s.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Not authenticated")
    # active org comes from the server-side session, never from the client
    m = db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.org_id == s.org_id))
    if not m:
        raise HTTPException(status_code=403, detail="No membership in organization")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, s.csrf_token):
            from app.observability.audit import record_security_event
            record_security_event(db, s.org_id, user.id, "csrf_rejected", "medium",
                                  "Missing or invalid CSRF token", {"path": request.url.path}, request_id_of(request))
            raise HTTPException(status_code=403, detail="CSRF validation failed")
    org = db.get(Organization, s.org_id)
    perms = set(ROLES.get(m.role.key, {}).get("permissions", set()))
    # DB role-permission rows can only narrow the code-defined matrix (defense against tampering)
    if m.role.permissions:
        perms &= {p.key for p in m.role.permissions}
    return Ctx(user=user, org=org, membership=m, session=s, request_id=request_id_of(request),
               ip=request.client.host if request.client else "", permissions=perms)


def require(perm: str):
    def dep(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        ctx.require(perm)
        return ctx
    return dep
