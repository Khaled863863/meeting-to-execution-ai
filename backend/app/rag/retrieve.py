"""Permission-filtered hybrid retrieval (semantic + keyword). Authorization is applied BEFORE ranking,
so unauthorized content never reaches scoring, the cache, or the LLM."""
from __future__ import annotations

import hashlib
import math
import time
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.embeddings import cosine_matrix, get_embedder
from app.ai.textutil import tokens
from app.models import Document, KnowledgeChunk, Meeting, MeetingParticipant
from app.observability.telemetry import record_event
from app.security.rbac import can_view_meeting


def accessible_ids(db: Session, ctx) -> tuple[set[int], set[int]]:
    meetings = db.scalars(select(Meeting).where(Meeting.org_id == ctx.org_id)).all()
    parts: dict[int, set[int]] = {}
    for mid, uid in db.execute(select(MeetingParticipant.meeting_id, MeetingParticipant.user_id)
                               .join(Meeting, Meeting.id == MeetingParticipant.meeting_id)
                               .where(Meeting.org_id == ctx.org_id)).all():
        if uid:
            parts.setdefault(mid, set()).add(uid)
    allowed_m = {m.id for m in meetings if can_view_meeting(ctx, m, parts.get(m.id, set()))}
    docs = db.scalars(select(Document).where(Document.org_id == ctx.org_id)).all()
    allowed_d = set()
    for d in docs:
        if d.meeting_id and d.meeting_id not in allowed_m:
            continue
        if d.access_scope == "organization" or d.created_by == ctx.user_id:
            allowed_d.add(d.id)
        elif d.access_scope == "department" and (d.department_id == ctx.department_id or ctx.role_key == "executive"):
            allowed_d.add(d.id)
    return allowed_m, allowed_d


def permission_scope_hash(db: Session, ctx) -> str:
    m, d = accessible_ids(db, ctx)
    raw = f"{ctx.org_id}|{ctx.role_key}|{ctx.department_id}|{sorted(m)}|{sorted(d)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def retrieve(db: Session, ctx, query: str, k: int = 8, source_types: list[str] | None = None,
             exclude_meeting_id: int | None = None, min_score: float = 0.05) -> list[dict]:
    t0 = time.perf_counter()
    allowed_m, allowed_d = accessible_ids(db, ctx)
    q = select(KnowledgeChunk).where(KnowledgeChunk.org_id == ctx.org_id)
    if source_types:
        q = q.where(KnowledgeChunk.source_type.in_(source_types))
    rows = [c for c in db.scalars(q).all()
            if (c.meeting_id is None or c.meeting_id in allowed_m)
            and (c.document_id is None or c.document_id in allowed_d)
            and (exclude_meeting_id is None or c.meeting_id != exclude_meeting_id)]
    if not rows:
        return []
    qv = get_embedder().embed([query])[0]
    sem = cosine_matrix(qv, [r.embedding for r in rows])
    qt = set(tokens(query))
    docs_toks = [Counter(tokens(r.title + " " + r.text)) for r in rows]
    n = len(rows)
    df = Counter(t for dt in docs_toks for t in set(dt) if t in qt)
    kw = []
    for dt in docs_toks:
        s = sum((1 + math.log(dt[t])) * math.log(1 + n / (1 + df[t])) for t in qt if dt.get(t))
        kw.append(s)
    mx = max(kw) or 1.0
    results = []
    for r, s_sem, s_kw in zip(rows, sem, kw):
        score = 0.65 * float(s_sem) + 0.35 * (s_kw / mx)
        if score >= min_score:
            results.append((score, r))
    results.sort(key=lambda x: -x[0])
    out = []
    for i, (score, r) in enumerate(results[:k], start=1):
        out.append({"n": i, "chunk_id": r.id, "source_type": r.source_type, "source_id": r.source_id,
                    "meeting_id": r.meeting_id, "document_id": r.document_id, "title": r.title, "text": r.text,
                    "source_ref": r.source_ref, "score": round(score, 4), "flagged_injection": r.flagged_injection,
                    "date": r.source_date.isoformat() if r.source_date else None})
    record_event("retrieval", "hybrid_search", org_id=ctx.org_id, latency_ms=(time.perf_counter() - t0) * 1000,
                 data={"candidates": n, "returned": len(out), "source_types": source_types or "all"})
    return out
