"""Grounded Q&A with citations + scoped semantic cache."""
from __future__ import annotations

import time
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import llm
from app.ai.embeddings import cosine_matrix, get_embedder
from app.ai.textutil import detect_language, split_sentences, tokens
from app.config import get_settings
from app.models import CacheEntry, Organization, utcnow
from app.observability.telemetry import record_event
from app.rag.retrieve import accessible_ids, permission_scope_hash, retrieve
from app.security.injection import wrap_untrusted

DECISION_WORDS = ("decided", "agreed", "decision", "approved", "postponed", "on hold", "قررنا", "اتفقنا", "تأجيل")


def _extractive_answer(question: str, sources: list[dict], lang: str) -> str:
    qt = set(tokens(question))
    decided, discussed = [], []
    for s in sources:
        best, best_score = None, 0
        for sent in split_sentences(s["text"]):
            sc = len(qt & set(tokens(sent)))
            if sc > best_score:
                best, best_score = sent, sc
        if best and best_score:
            line = f"- {best.strip()} [{s['n']}]"
            (decided if any(w in best.lower() for w in DECISION_WORDS) or s["source_type"] == "decision" else discussed).append(line)
    if not decided and not discussed:
        return ("لم أجد معلومات كافية في المصادر المصرح لك بها للإجابة على هذا السؤال." if lang == "ar"
                else "I could not find enough information in the sources you are authorized to see to answer this.")
    parts = []
    if decided:
        parts.append(("القرارات المسجلة:" if lang == "ar" else "Recorded decisions and outcomes:") + "\n" + "\n".join(decided[:4]))
    if discussed:
        parts.append(("ما تمت مناقشته:" if lang == "ar" else "Related discussion and records:") + "\n" + "\n".join(discussed[:4]))
    return "\n\n".join(parts)


def ask(db: Session, ctx, question: str, use_cache: bool = True) -> dict:
    t0 = time.perf_counter()
    st = get_settings()
    org = db.get(Organization, ctx.org_id)
    lang = detect_language(question)
    rt = llm.route("knowledge_qa", sensitive=True, language=lang, org_id=ctx.org_id)
    scope = permission_scope_hash(db, ctx)
    qv = get_embedder().embed([question])[0]
    model_id = f"{rt.provider}:{rt.model}"
    if use_cache:
        entries = db.scalars(select(CacheEntry).where(
            CacheEntry.org_id == ctx.org_id, CacheEntry.scope_hash == scope, CacheEntry.kb_version == org.kb_version,
            CacheEntry.model == model_id, CacheEntry.prompt_version == llm.PROMPT_VERSION,
            CacheEntry.context_key == "qa", CacheEntry.expires_at > utcnow())).all()
        if entries:
            sims = cosine_matrix(qv, [e.query_embedding for e in entries])
            best = int(sims.argmax())
            if sims[best] >= st.cache_similarity_threshold:
                e = entries[best]
                # defense in depth: re-validate every citation against current permissions
                allowed_m, allowed_d = accessible_ids(db, ctx)
                cits = e.response.get("citations", [])
                if all((c.get("meeting_id") is None or c["meeting_id"] in allowed_m) and
                       (c.get("document_id") is None or c["document_id"] in allowed_d) for c in cits):
                    e.hits += 1
                    db.commit()
                    ms = (time.perf_counter() - t0) * 1000
                    record_event("cache", "qa_cache", org_id=ctx.org_id, status="hit", latency_ms=ms,
                                 data={"similarity": round(float(sims[best]), 4)})
                    record_event("qa", "knowledge_qa", org_id=ctx.org_id, status="cache_hit", latency_ms=ms)
                    return {**e.response, "cache": {"hit": True, "similarity": round(float(sims[best]), 4)},
                            "latency_ms": round(ms, 1)}
        record_event("cache", "qa_cache", org_id=ctx.org_id, status="miss")

    sources = retrieve(db, ctx, question, k=6)
    usable = [s for s in sources if not s["flagged_injection"]]
    excluded = len(sources) - len(usable)
    answer, method = None, "extractive (deterministic, no LLM)"
    if rt.provider != "rule_based" and usable:
        try:
            src_txt = "\n\n".join(wrap_untrusted(f"[{s['n']}] {s['source_type']}: {s['title']}", s["text"]) for s in usable)
            system = llm.load_prompt("system_prompt").replace("{org_name}", org.name)
            user = llm.load_prompt("knowledge_qa").format(language="Arabic" if lang == "ar" else "English",
                                                          question=question, sources=src_txt)
            raw = llm.chat_json(rt, system, user + '\nReturn JSON {"answer": str, "cited": [int]}', org_id=ctx.org_id, name="knowledge_qa")
            answer = str(raw.get("answer", ""))[:4000]
            cited = {int(c) for c in raw.get("cited", []) if str(c).isdigit()}
            if not cited or not cited <= {s["n"] for s in usable}:
                answer = None  # invalid citations → don't trust
            else:
                method = f"llm ({model_id})"
        except (llm.LLMUnavailable, llm.LLMOutputInvalid, ValueError):
            answer = None
    if answer is None:
        answer = _extractive_answer(question, usable, lang)
    citations = [{"n": s["n"], "source_type": s["source_type"], "source_id": s["source_id"], "title": s["title"],
                  "meeting_id": s["meeting_id"], "document_id": s["document_id"], "snippet": s["text"][:300],
                  "source_ref": s["source_ref"], "date": s["date"], "score": s["score"]} for s in usable]
    resp = {"question": question, "answer": answer, "method": method, "citations": citations,
            "excluded_flagged_sources": excluded, "language": lang}
    if use_cache and citations:
        db.add(CacheEntry(org_id=ctx.org_id, scope_hash=scope, kb_version=org.kb_version, model=model_id,
                          prompt_version=llm.PROMPT_VERSION, context_key="qa", query=question[:2000], query_embedding=qv,
                          response=resp, expires_at=utcnow() + timedelta(minutes=st.cache_ttl_minutes)))
        db.commit()
    ms = (time.perf_counter() - t0) * 1000
    record_event("qa", "knowledge_qa", org_id=ctx.org_id, status="cache_miss", latency_ms=ms)
    return {**resp, "cache": {"hit": False}, "latency_ms": round(ms, 1)}
