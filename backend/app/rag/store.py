"""RAG ingestion: chunk, embed and store with permission metadata. Bumps org.kb_version (cache invalidation)."""
from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.ai.embeddings import get_embedder
from app.ai.textutil import detect_language
from app.ingestion import sec_to_ts
from app.models import KnowledgeChunk, Organization
from app.security.injection import is_suspicious

WINDOW_CHARS = 900


def _bump(db: Session, org_id: int) -> None:
    org = db.get(Organization, org_id)
    if org:
        org.kb_version = (org.kb_version or 0) + 1


def replace_chunks(db: Session, org_id: int, source_type: str, source_id: int, chunks: list[dict]) -> int:
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.org_id == org_id, KnowledgeChunk.source_type == source_type,
                                            KnowledgeChunk.source_id == source_id))
    if chunks:
        emb = get_embedder()
        vecs = emb.embed([f"{c.get('title', '')}\n{c['text']}" for c in chunks])
        for i, (c, v) in enumerate(zip(chunks, vecs)):
            db.add(KnowledgeChunk(
                org_id=org_id, source_type=source_type, source_id=source_id, chunk_index=i,
                meeting_id=c.get("meeting_id"), document_id=c.get("document_id"), title=c.get("title", "")[:300],
                text=c["text"], source_ref=c.get("source_ref", {}), department_id=c.get("department_id"),
                access_scope=c.get("access_scope", "organization"), language=detect_language(c["text"]),
                embedding=v, embedding_model=emb.name, flagged_injection=is_suspicious(c["text"]),
                source_date=c.get("source_date")))
    _bump(db, org_id)
    return len(chunks)


def index_meeting_segments(db: Session, meeting, segments) -> int:
    chunks, buf, refs = [], [], []

    def flush():
        if buf:
            chunks.append({
                "title": meeting.title, "text": "\n".join(buf), "meeting_id": meeting.id,
                "department_id": meeting.department_id, "access_scope": meeting.confidentiality,
                "source_date": meeting.meeting_date,
                "source_ref": {"segments": [r["idx"] for r in refs], "start": refs[0]["ts"],
                               "speakers": sorted({r["spk"] for r in refs if r["spk"]}),
                               "page": refs[0]["page"]}})
            buf.clear()
            refs.clear()

    for s in segments:
        line = f"{s.speaker}: {s.text}" if s.speaker else s.text
        if sum(len(b) for b in buf) + len(line) > WINDOW_CHARS:
            flush()
        buf.append(line)
        refs.append({"idx": s.idx, "ts": sec_to_ts(s.start_sec), "spk": s.speaker, "page": s.page})
    flush()
    return replace_chunks(db, meeting.org_id, "meeting", meeting.id, chunks)


def index_document(db: Session, doc, segments) -> int:
    chunks, buf, pages = [], [], []
    for s in segments:
        if sum(len(b) for b in buf) + len(s.text) > WINDOW_CHARS and buf:
            chunks.append({"title": doc.title, "text": "\n".join(buf), "document_id": doc.id, "meeting_id": doc.meeting_id,
                           "department_id": doc.department_id, "access_scope": doc.access_scope,
                           "source_ref": {"pages": sorted({p for p in pages if p}), "segments_from": s.idx - len(buf)}})
            buf, pages = [], []
        buf.append(s.text)
        pages.append(s.page)
    if buf:
        chunks.append({"title": doc.title, "text": "\n".join(buf), "document_id": doc.id, "meeting_id": doc.meeting_id,
                       "department_id": doc.department_id, "access_scope": doc.access_scope,
                       "source_ref": {"pages": sorted({p for p in pages if p})}})
    return replace_chunks(db, doc.org_id, "document", doc.id, chunks)


def index_record(db: Session, org_id: int, source_type: str, source_id: int, title: str, text: str, *,
                 meeting_id: int | None = None, department_id: int | None = None, source_ref: dict | None = None,
                 source_date=None, access_scope: str = "organization") -> int:
    return replace_chunks(db, org_id, source_type, source_id, [{
        "title": title, "text": text, "meeting_id": meeting_id, "department_id": department_id,
        "source_ref": source_ref or {}, "source_date": source_date, "access_scope": access_scope}])
