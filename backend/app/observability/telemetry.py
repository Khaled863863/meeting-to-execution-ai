"""Structured AI/application telemetry. Stores metadata only — never transcripts, secrets or full prompts."""
from __future__ import annotations

import contextvars
import time
from contextlib import contextmanager

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import AgentEvent

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")

# Rough local-compute cost estimate per 1K tokens (USD). Local models: electricity-only approximation;
# external providers would plug their published price here.
COST_PER_1K = {"ollama": 0.0, "rule_based": 0.0, "external": 0.002, "hashing": 0.0}


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def record_event(event_type: str, name: str, *, org_id: int | None = None, workflow_run_id: int | None = None,
                 status: str = "ok", latency_ms: float = 0, tokens_in: int = 0, tokens_out: int = 0,
                 provider: str = "", data: dict | None = None) -> None:
    cost = (tokens_in + tokens_out) / 1000 * COST_PER_1K.get(provider, 0.0)
    from app.models import utcnow
    from app.observability.writer import enqueue
    enqueue(AgentEvent(org_id=org_id, workflow_run_id=workflow_run_id, request_id=request_id_var.get(),
                       event_type=event_type, name=name, status=status, latency_ms=round(latency_ms, 2),
                       tokens_in=tokens_in, tokens_out=tokens_out, est_cost_usd=cost, data=data or {}, created_at=utcnow()))


@contextmanager
def timed(event_type: str, name: str, **kw):
    t0 = time.perf_counter()
    info: dict = {"status": "ok", "data": kw.pop("data", {})}
    try:
        yield info
    except Exception as e:
        info["status"] = "error"
        info["data"] = {**info["data"], "error": type(e).__name__}
        raise
    finally:
        record_event(event_type, name, latency_ms=(time.perf_counter() - t0) * 1000, status=info["status"],
                     data=info["data"], tokens_in=info.get("tokens_in", 0), tokens_out=info.get("tokens_out", 0),
                     provider=info.get("provider", ""), **kw)


def summary(org_id: int) -> dict:
    from app.observability.writer import flush
    flush()
    with SessionLocal() as s:
        rows = s.execute(
            select(AgentEvent.event_type, AgentEvent.status, func.count(), func.avg(AgentEvent.latency_ms),
                   func.sum(AgentEvent.tokens_in), func.sum(AgentEvent.tokens_out), func.sum(AgentEvent.est_cost_usd))
            .where((AgentEvent.org_id == org_id) | (AgentEvent.org_id.is_(None)))
            .group_by(AgentEvent.event_type, AgentEvent.status)).all()
        by_type: dict[str, dict] = {}
        for et, st, n, avg, ti, to, cost in rows:
            d = by_type.setdefault(et, {"count": 0, "errors": 0, "avg_latency_ms": 0.0, "tokens_in": 0,
                                        "tokens_out": 0, "est_cost_usd": 0.0})
            d["avg_latency_ms"] = round((d["avg_latency_ms"] * d["count"] + (avg or 0) * n) / (d["count"] + n), 2)
            d["count"] += n
            if st not in ("ok", "hit", "miss"):
                d["errors"] += n
            d["tokens_in"] += ti or 0
            d["tokens_out"] += to or 0
            d["est_cost_usd"] = round(d["est_cost_usd"] + (cost or 0), 6)
        cache = dict(s.execute(select(AgentEvent.status, func.count()).where(
            AgentEvent.org_id == org_id, AgentEvent.event_type == "cache").group_by(AgentEvent.status)).all())
        lat = dict(s.execute(select(AgentEvent.status, func.avg(AgentEvent.latency_ms)).where(
            AgentEvent.org_id == org_id, AgentEvent.event_type == "qa").group_by(AgentEvent.status)).all())
        models = s.execute(select(AgentEvent.data, AgentEvent.name).where(
            AgentEvent.org_id == org_id, AgentEvent.event_type == "routing").order_by(AgentEvent.id.desc()).limit(20)).all()
        recent = s.scalars(select(AgentEvent).where(AgentEvent.org_id == org_id)
                           .order_by(AgentEvent.id.desc()).limit(40)).all()
        return {
            "by_type": by_type,
            "cache": {"hits": cache.get("hit", 0), "misses": cache.get("miss", 0),
                      "avg_latency_hit_ms": round(lat.get("cache_hit") or 0, 2),
                      "avg_latency_miss_ms": round(lat.get("cache_miss") or 0, 2)},
            "recent_routing": [{"name": n, **(d or {})} for d, n in models],
            "recent_events": [{"id": e.id, "type": e.event_type, "name": e.name, "status": e.status,
                               "latency_ms": e.latency_ms, "workflow_run_id": e.workflow_run_id,
                               "request_id": e.request_id, "created_at": e.created_at.isoformat()} for e in recent],
        }
