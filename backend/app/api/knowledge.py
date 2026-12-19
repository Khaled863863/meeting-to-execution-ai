from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.ingestion import DOC_EXT, UploadRejected, extract, store_bytes, validate_upload
from app.models import Document
from app.observability.audit import record_audit, record_security_event
from app.rag import qa, store
from app.rag.retrieve import accessible_ids, retrieve
from app.security.auth import Ctx, require
from app.security.injection import scan

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    use_cache: bool = True


@router.post("/ask")
def ask(body: AskIn, ctx: Ctx = Depends(require("knowledge.read")), db: Session = Depends(get_db)):
    findings = [f for f in scan(body.question) if f.severity == "high"]
    if findings:  # direct prompt injection: log it; the answer path stays grounded and tool-less anyway
        record_security_event(db, ctx.org_id, ctx.user_id, "direct_prompt_injection", "medium",
                              "Question contains instruction-override patterns", {"patterns": [f.pattern for f in findings]},
                              ctx.request_id)
    res = qa.ask(db, ctx, body.question, use_cache=body.use_cache)
    if findings:
        res["security_notice"] = ("Your question contained instructions that try to change the assistant's rules. "
                                  "They were ignored; the assistant can only answer from authorized sources and cannot take actions.")
    return res


@router.get("/search")
def search(q: str, source_type: str | None = None, ctx: Ctx = Depends(require("knowledge.read")), db: Session = Depends(get_db)):
    if not q.strip():
        return []
    return retrieve(db, ctx, q[:300], k=15, source_types=[source_type] if source_type else None)


@router.get("/documents")
def documents(ctx: Ctx = Depends(require("knowledge.read")), db: Session = Depends(get_db)):
    _, allowed = accessible_ids(db, ctx)
    rows = db.scalars(select(Document).where(Document.org_id == ctx.org_id, Document.id.in_(allowed or {-1}))
                      .order_by(Document.id.desc())).all()
    return [{"id": d.id, "title": d.title, "filename": d.filename, "doc_type": d.doc_type, "meeting_id": d.meeting_id,
             "access_scope": d.access_scope, "size_bytes": d.size_bytes, "page_count": d.page_count,
             "injection_flags": d.injection_flags, "created_at": d.created_at.isoformat()} for d in rows]


@router.get("/documents/{doc_id}")
def document_detail(doc_id: int, ctx: Ctx = Depends(require("knowledge.read")), db: Session = Depends(get_db)):
    _, allowed = accessible_ids(db, ctx)
    d = db.get(Document, doc_id)
    if not d or d.org_id != ctx.org_id or d.id not in allowed:
        raise HTTPException(status_code=404, detail="Not found")
    return {"id": d.id, "title": d.title, "filename": d.filename, "doc_type": d.doc_type, "text": d.extracted_text[:50_000],
            "injection_flags": d.injection_flags, "page_count": d.page_count}


@router.post("/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), title: str = Form(""), doc_type: str = Form("reference"),
                          access_scope: str = Form("organization"), ctx: Ctx = Depends(require("knowledge.upload")),
                          db: Session = Depends(get_db)):
    if doc_type not in ("policy", "reference", "minutes") or access_scope not in ("organization", "department", "restricted"):
        raise HTTPException(status_code=422, detail="invalid doc_type or access_scope")
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    try:
        ext = validate_upload(file.filename or "", data, DOC_EXT)
    except UploadRejected as e:
        record_security_event(db, ctx.org_id, ctx.user_id, "upload_rejected", "low", f"Upload rejected: {e}", {}, ctx.request_id)
        raise HTTPException(status_code=400, detail=f"Upload rejected: {e}")
    path, sha = store_bytes(ctx.org_id, data, ext)
    ex = extract(file.filename, data)
    flags = scan(ex.text)
    if flags:
        record_security_event(db, ctx.org_id, ctx.user_id, "suspicious_content_uploaded", "high",
                              "Knowledge document contains possible embedded instructions (indexed but quarantined from AI context)",
                              {"patterns": [f.pattern for f in flags]}, ctx.request_id)
    d = Document(org_id=ctx.org_id, title=(title or Path(file.filename).stem)[:300], filename=Path(file.filename).name[:300],
                 mime=file.content_type or "", size_bytes=len(data), sha256=sha, storage_path=path, doc_type=doc_type,
                 department_id=ctx.department_id, access_scope=access_scope, page_count=ex.page_count,
                 injection_flags=len(flags), extracted_text=ex.text[:500_000], created_by=ctx.user_id)
    db.add(d)
    db.flush()
    n = store.index_document(db, d, ex.segments)
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "document.uploaded", "document", d.id, details={"chunks": n, "flags": len(flags)})
    return {"id": d.id, "chunks": n, "injection_flags": len(flags)}
