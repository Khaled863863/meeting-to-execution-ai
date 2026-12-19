"""ToolGateway: the single, deterministic enforcement point for every integration call
(UI, workflow, scheduler, MCP). Even if an LLM is manipulated, it cannot get past these checks:
allowlist → permission → strict schema → recipient/content validation → approval-hash or policy →
idempotency → timeout → audit."""
from __future__ import annotations

import concurrent.futures
import time
from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.approvals import integrity_ok, is_expired, tool_call_hash
from app.integrations.adapters import ToolUnavailable, get_adapter
from app.integrations.tools import REGISTRY
from app.models import Approval, AutomationPolicy, EmployeeProfile, ExternalMapping, IntegrationConnection, Organization, utcnow
from app.observability.audit import record_audit, record_security_event
from app.observability.telemetry import record_event
from app.security.injection import scan

_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)


class ToolDenied(Exception):
    def __init__(self, reason: str, code: str = "denied"):
        super().__init__(reason)
        self.reason, self.code = reason, code


class ToolFailed(Exception):
    pass


@dataclass
class Actor:
    """Who is calling. Built server-side (from a session, or the scheduler's system identity)."""
    org_id: int
    user_id: int | None
    role_key: str
    permissions: set[str]
    request_id: str = ""
    origin: str = "user"  # user | workflow | scheduler | mcp | llm_proposal
    department_id: int | None = None

    @classmethod
    def from_ctx(cls, ctx, origin: str = "user") -> Actor:
        return cls(ctx.org_id, ctx.user_id, ctx.role_key, set(ctx.permissions), ctx.request_id, origin, ctx.department_id)


SYSTEM_PERMISSIONS = {"tools.hr.read", "tools.jira.read", "tools.slack.read", "tools.slack.send", "tools.jira.write"}


def system_actor(org_id: int, origin: str = "scheduler") -> Actor:
    # The system identity can only perform writes covered by an enabled automation policy or an approval.
    return Actor(org_id, None, "system", set(SYSTEM_PERMISSIONS), origin=origin)


@dataclass
class ToolResult:
    tool: str
    ok: bool
    data: dict | list = field(default_factory=dict)
    simulated: bool = True
    duplicate_prevented: bool = False


def _mode(db: Session, org_id: int, provider: str) -> str:
    c = db.scalar(select(IntegrationConnection).where(IntegrationConnection.org_id == org_id,
                                                      IntegrationConnection.provider == provider))
    return c.mode if c else "demo"


def _deny(db, actor: Actor, tool: str, reason: str, code: str, details: dict | None = None, severity="high"):
    record_security_event(db, actor.org_id, actor.user_id, f"tool_{code}", severity,
                          f"Blocked {tool}: {reason}", {"tool": tool, "origin": actor.origin, **(details or {})},
                          actor.request_id)
    record_audit(db, actor.org_id, actor.user_id, f"tool.{tool}", "tool", tool, "denied",
                 {"reason": reason, "origin": actor.origin}, actor.request_id)
    record_event("tool_call", tool, org_id=actor.org_id, status="denied", data={"code": code})
    raise ToolDenied(reason, code)


def _validate_slack(db: Session, actor: Actor, args: dict, tool: str) -> None:
    org = db.get(Organization, actor.org_id)
    channels = set((org.settings or {}).get("slack_channels", []))
    if not args.get("channel") and not args.get("recipient_employee_id"):
        _deny(db, actor, tool, "no recipient", "invalid_recipient", severity="medium")
    if args.get("channel") and args["channel"] not in channels:
        _deny(db, actor, tool, f"channel {args['channel']} is not in the organization's allowlist", "invalid_recipient",
              {"channel": args["channel"]})
    if args.get("recipient_employee_id"):
        e = db.get(EmployeeProfile, args["recipient_employee_id"])
        if not e or e.org_id != actor.org_id or not e.is_active:
            _deny(db, actor, tool, "recipient is not an active employee of this organization", "invalid_recipient")
    findings = [f for f in scan(args.get("text", "")) if f.severity == "high"]
    if findings:
        _deny(db, actor, tool, "message content contains suspicious instructions", "unsafe_content",
              {"patterns": [f.pattern for f in findings]})
    if "http://" in args.get("text", "") or "https://" in args.get("text", ""):
        _deny(db, actor, tool, "external links are not allowed in automated messages", "unsafe_content", severity="medium")


def _policy_allows(db: Session, actor: Actor, tool: str, args: dict, policy_key: str) -> bool:
    p = db.scalar(select(AutomationPolicy).where(AutomationPolicy.org_id == actor.org_id, AutomationPolicy.key == policy_key))
    if not p or not p.enabled:
        return False
    cfg = p.config or {}
    if tool not in cfg.get("allowed_tools", []):
        return False
    if tool == "slack.send_message":
        if args.get("kind") not in cfg.get("allowed_kinds", []):
            return False
        if cfg.get("internal_only", True) and args.get("channel") and args["channel"] not in cfg.get("channels", []):
            return False
    if tool == "jira.update_issue":
        allowed_fields = set(cfg.get("allowed_fields", ["status"]))
        changed = {k for k in ("status", "due_date", "assignee_employee_id") if args.get(k) is not None}
        if not changed or not changed <= allowed_fields:
            return False
    return True


def invoke(db: Session, actor: Actor, tool: str, args: dict, *, approval_id: int | None = None,
           policy_key: str | None = None) -> ToolResult:
    t0 = time.perf_counter()
    # 1. allowlist
    spec = REGISTRY.get(tool)
    if not spec:
        _deny(db, actor, tool, "tool is not allowlisted", "not_allowlisted")
    # 2. permission (deterministic, outside the model)
    if spec.permission not in actor.permissions:
        _deny(db, actor, tool, f"actor lacks {spec.permission}", "permission_denied")
    # 3. strict schema
    try:
        parsed = spec.input_model.model_validate(args)
    except ValidationError as e:
        _deny(db, actor, tool, "invalid arguments", "invalid_arguments",
              {"errors": [err["loc"] for err in e.errors()][:5]}, severity="medium")
    clean = parsed.model_dump(mode="json")
    # 4. content / recipient validation
    if tool == "slack.send_message":
        _validate_slack(db, actor, clean, tool)
    # 5. approval or automation policy for writes
    if spec.access == "write":
        if actor.origin == "llm_proposal":
            _deny(db, actor, tool, "model-proposed write actions cannot execute without human approval",
                  "approval_required")
        if approval_id is not None:
            a = db.get(Approval, approval_id)
            if not a or a.org_id != actor.org_id:
                _deny(db, actor, tool, "approval not found for this organization", "approval_invalid")
            if a.status not in ("approved", "executing"):
                _deny(db, actor, tool, f"approval is {a.status}", "approval_invalid")
            if is_expired(a) and a.status == "approved":
                _deny(db, actor, tool, "approval expired", "approval_expired", severity="medium")
            if not integrity_ok(a):
                _deny(db, actor, tool, "approved payload was modified after approval", "approval_tampered")
            allowed_hashes = {tool_call_hash(c["tool"], c["args"]) for c in a.payload.get("tool_calls", [])}
            if tool_call_hash(tool, clean) not in allowed_hashes:
                _deny(db, actor, tool, "arguments do not match the approved payload", "approval_mismatch")
        elif policy_key is not None:
            if not _policy_allows(db, actor, tool, clean, policy_key):
                _deny(db, actor, tool, f"not permitted by automation policy {policy_key}", "policy_denied")
        elif spec.requires_approval:
            _deny(db, actor, tool, "this action requires human approval", "approval_required")
    # 6. idempotency for writes
    idem_key = None
    if tool == "jira.create_issue":
        idem_key = f"jira.create:{actor.org_id}:task:{clean['local_task_id']}"
    elif tool == "slack.send_message" and clean.get("dedupe_key"):
        idem_key = f"slack:{actor.org_id}:{clean['dedupe_key']}"
    if idem_key:
        existing = db.scalar(select(ExternalMapping).where(ExternalMapping.idempotency_key == idem_key))
        if existing:
            record_event("tool_call", tool, org_id=actor.org_id, status="duplicate_prevented")
            return ToolResult(tool, True, {"key": existing.external_id, "url": existing.external_url,
                                           "simulated": existing.simulated}, existing.simulated, True)
    # 7. execute with timeout
    mode = _mode(db, actor.org_id, spec.provider)
    try:
        adapter = get_adapter(db, actor.org_id, spec.provider, mode)
        method = getattr(adapter, tool.split(".", 1)[1])
        kwargs = parsed.model_dump()  # python types (dates) for adapters
        if mode == "connected" or getattr(adapter, "threaded", False):
            fut = _pool.submit(method, **kwargs)
            data = fut.result(timeout=spec.timeout_s)
        else:  # demo adapters share the DB session (not thread-safe) — run inline
            data = method(**kwargs)
    except concurrent.futures.TimeoutError:
        record_event("tool_call", tool, org_id=actor.org_id, status="timeout", latency_ms=(time.perf_counter() - t0) * 1000)
        record_audit(db, actor.org_id, actor.user_id, f"tool.{tool}", "tool", tool, "failed", {"error": "timeout"}, actor.request_id)
        raise ToolFailed("timeout")
    except ToolUnavailable as e:
        record_event("tool_call", tool, org_id=actor.org_id, status="unavailable")
        raise ToolFailed(f"unavailable: {e}") from e
    except (LookupError, RuntimeError, ValueError) as e:
        record_event("tool_call", tool, org_id=actor.org_id, status="error")
        record_audit(db, actor.org_id, actor.user_id, f"tool.{tool}", "tool", tool, "failed", {"error": str(e)[:200]}, actor.request_id)
        raise ToolFailed(str(e)) from e
    except Exception as e:  # network errors in connected mode
        record_event("tool_call", tool, org_id=actor.org_id, status="error", data={"error": type(e).__name__})
        raise ToolFailed(type(e).__name__) from e
    simulated = bool(getattr(adapter, "simulated", True))
    if idem_key:
        ext_id = data.get("key") or data.get("message_id") or ""
        db.add(ExternalMapping(org_id=actor.org_id, provider=spec.provider,
                               local_type="task" if tool == "jira.create_issue" else "message",
                               local_id=clean.get("local_task_id") or 0, external_id=str(ext_id),
                               external_url=data.get("url", ""), idempotency_key=idem_key, simulated=simulated))
    conn = db.scalar(select(IntegrationConnection).where(IntegrationConnection.org_id == actor.org_id,
                                                         IntegrationConnection.provider == spec.provider))
    if conn:
        conn.last_sync_at = utcnow()
    db.flush()
    if spec.access == "write":
        record_audit(db, actor.org_id, actor.user_id, f"tool.{tool}", "tool", tool, "success",
                     {"simulated": simulated, "approval_id": approval_id, "policy": policy_key, "origin": actor.origin,
                      "result": {k: v for k, v in (data.items() if isinstance(data, dict) else []) if k in ("key", "message_id", "channel")}},
                     actor.request_id, actor_label=f"user:{actor.user_id}" if actor.user_id else f"system:{actor.origin}")
    record_event("tool_call", tool, org_id=actor.org_id, latency_ms=(time.perf_counter() - t0) * 1000,
                 data={"mode": mode, "simulated": simulated, "access": spec.access})
    return ToolResult(tool, True, data, simulated)
