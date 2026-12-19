from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ai import transcription
from app.ai.textutil import detect_language
from app.api.common import get_meeting, get_owned, lookup_maps, ser_item, ser_meeting, ser_project, ser_task, visible_meeting_ids
from app.approvals import create_approval
from app.db import get_db
from app.ingestion import AUDIO_EXT, DOC_EXT, Segment, UploadRejected, extract, parse_transcript, store_bytes, validate_upload
from app.models import (
    AnalysisResult, Department, Document, ExtractedItem, Meeting, MeetingParticipant, Project, Recording, Task,
    Transcript, TranscriptSegment, WorkflowRun,
)
from app.observability.audit import record_audit, record_security_event
from app.rag import store
from app.security.auth import Ctx, get_ctx, require
from app.security.injection import scan
from app.workflow import pipeline

router = APIRouter(tags=["meetings"])
DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"


class ParticipantIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    user_id: int | None = None
    role_label: str = Field(default="", max_length=100)


class MeetingIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    description: str = Field(default="", max_length=5000)
    meeting_date: date
    department_id: int | None = None
    confidentiality: str = Field(default="organization", pattern="^(organization|department|restricted)$")
    language: str = Field(default="auto", pattern="^(auto|en|ar|mixed)$")
    participants: list[ParticipantIn] = Field(default_factory=list, max_length=100)


class MeetingPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    is_archived: bool | None = None


class TranscriptIn(BaseModel):
    text: str = Field(min_length=10, max_length=500_000)


class SegmentPatch(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    speaker_label: str | None = Field(default=None, max_length=200)


class ItemPatch(BaseModel):
    action: str = Field(pattern="^(accept|reject|edit|reset)$")
    text: str | None = Field(default=None, max_length=1200)


class ProcessIn(BaseModel):
    force_rule_based: bool = False


def _can_edit_meeting(ctx: Ctx, m: Meeting) -> None:
    ctx.require("meetings.review")
    if m.organizer_user_id != ctx.user_id and ctx.role_key not in ("dept_manager", "org_admin") and \
            not (ctx.role_key == "organizer" and m.department_id == ctx.department_id):
        raise HTTPException(status_code=403, detail="Only the organizer or a manager can modify this meeting")
    if ctx.role_key == "dept_manager" and m.department_id not in (None, ctx.department_id) and m.organizer_user_id != ctx.user_id:
        raise HTTPException(status_code=403, detail="Outside your department scope")


def _save_transcript(db: Session, m: Meeting, segs: list[Segment], source: str, raw: str, user_id: int) -> Transcript:
    db.execute(update(Transcript).where(Transcript.meeting_id == m.id).values(is_current=False))
    ver = (db.scalar(select(Transcript.version).where(Transcript.meeting_id == m.id).order_by(Transcript.version.desc())) or 0) + 1
    t = Transcript(meeting_id=m.id, version=ver, source=source, language=detect_language(raw), text=raw, created_by=user_id)
    for s in segs:
        t.segments.append(TranscriptSegment(idx=s.idx, start_sec=s.start_sec, end_sec=s.end_sec, page=s.page,
                                            speaker_label=s.speaker, speaker_verified=False, text=s.text,
                                            language=s.language, flagged_injection=any(f.severity == "high" for f in scan(s.text))))
    db.add(t)
    if m.language == "auto":
        m.language = t.language
    db.flush()
    return t


def _flag_events(db: Session, ctx: Ctx, m: Meeting, text: str, source: str) -> int:
    findings = scan(text)
    if findings:
        record_security_event(db, ctx.org_id, ctx.user_id, "suspicious_content_uploaded", "high",
                              f"Uploaded {source} for meeting #{m.id} contains possible embedded instructions",
                              {"meeting_id": m.id, "patterns": [f.pattern for f in findings]}, ctx.request_id)
    return len(findings)


@router.get("/meetings")
def list_meetings(archived: bool = False, q: str | None = None, ctx: Ctx = Depends(require("meetings.read")),
                  db: Session = Depends(get_db)):
    ids = visible_meeting_ids(db, ctx)
    query = select(Meeting).where(Meeting.org_id == ctx.org_id, Meeting.id.in_(ids or {-1}), Meeting.is_archived.is_(archived))
    if q:
        query = query.where(Meeting.title.ilike(f"%{q[:100]}%"))
    depts, _ = lookup_maps(db, ctx.org_id)
    rows = db.scalars(query.order_by(Meeting.meeting_date.desc(), Meeting.id.desc())).all()
    out = []
    for m in rows:
        d = ser_meeting(m, depts)
        d["counts"] = dict(db.execute(select(ExtractedItem.category, func.count())
                                      .join(AnalysisResult, AnalysisResult.id == ExtractedItem.analysis_id)
                                      .where(ExtractedItem.meeting_id == m.id, AnalysisResult.is_current.is_(True))
                                      .group_by(ExtractedItem.category)).all())
        out.append(d)
    return out


@router.post("/meetings", status_code=201)
def create_meeting(body: MeetingIn, ctx: Ctx = Depends(require("meetings.create")), db: Session = Depends(get_db)):
    if body.department_id:
        get_owned(db, Department, body.department_id, ctx)
    m = Meeting(org_id=ctx.org_id, title=body.title, description=body.description, meeting_date=body.meeting_date,
                department_id=body.department_id, organizer_user_id=ctx.user_id, confidentiality=body.confidentiality,
                language=body.language, status="uploaded", source_type="manual")
    db.add(m)
    db.flush()
    db.add(MeetingParticipant(meeting_id=m.id, user_id=ctx.user_id, display_name=ctx.user.name, role_label="organizer"))
    for p in body.participants:
        uid = None
        if p.user_id:  # only users of this organization may be linked
            from app.models import Membership
            uid = p.user_id if db.scalar(select(Membership.id).where(Membership.user_id == p.user_id,
                                                                     Membership.org_id == ctx.org_id)) else None
        db.add(MeetingParticipant(meeting_id=m.id, user_id=uid, display_name=p.display_name, role_label=p.role_label))
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "meeting.created", "meeting", m.id, request_id=ctx.request_id)
    return ser_meeting(m)


@router.get("/meetings/{meeting_id}")
def meeting_detail(meeting_id: int, ctx: Ctx = Depends(require("meetings.read")), db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id, ctx)
    depts, emps = lookup_maps(db, ctx.org_id)
    t = pipeline.current_transcript(db, m.id)
    ar = db.scalar(select(AnalysisResult).where(AnalysisResult.meeting_id == m.id, AnalysisResult.is_current.is_(True)))
    items = db.scalars(select(ExtractedItem).where(ExtractedItem.analysis_id == ar.id).order_by(ExtractedItem.id)).all() if ar else []
    projects = db.scalars(select(Project).where(Project.source_meeting_id == m.id)).all()
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.meeting_id == m.id).order_by(WorkflowRun.id.desc()))
    docs = db.scalars(select(Document).where(Document.meeting_id == m.id)).all()
    recs = db.scalars(select(Recording).where(Recording.meeting_id == m.id).order_by(Recording.chunk_index)).all()
    parts = db.scalars(select(MeetingParticipant).where(MeetingParticipant.meeting_id == m.id)).all()
    tasks = db.scalars(select(Task).where(Task.project_id.in_([p.id for p in projects] or [-1]))).all()
    return {
        "meeting": ser_meeting(m, depts),
        "participants": [{"display_name": p.display_name, "role_label": p.role_label, "user_id": p.user_id} for p in parts],
        "transcript": None if not t else {
            "id": t.id, "version": t.version, "source": t.source, "language": t.language,
            "segments": [{"id": s.id, "idx": s.idx, "start_sec": s.start_sec, "end_sec": s.end_sec, "page": s.page,
                          "speaker_label": s.speaker_label, "speaker_verified": s.speaker_verified, "text": s.text,
                          "language": s.language, "flagged_injection": s.flagged_injection} for s in t.segments]},
        "analysis": None if not ar else {
            "id": ar.id, "version": ar.version, "analyzer": ar.analyzer, "prompt_version": ar.prompt_version,
            "executive_summary": ar.executive_summary, "summary_method": ar.summary_method, "language": ar.language,
            "related_knowledge": ar.related_knowledge, "security_findings": ar.security_findings,
            "is_ai_inference": not ar.analyzer.startswith("rule_based")},
        "items": [ser_item(i) for i in items],
        "projects": [ser_project(p, depts, emps) for p in projects],
        "tasks": [ser_task(x, emps) for x in tasks],
        "run": None if not run else {"id": run.id, "status": run.status, "current_stage": run.current_stage,
                                     "stages": run.stages, "error": run.error,
                                     "context": {k: v for k, v in (run.context or {}).items() if k in (
                                         "duplicates", "plan_warnings", "security_findings", "analyzer", "flagged_segments",
                                         "segments", "project_id")}},
        "documents": [{"id": d.id, "title": d.title, "filename": d.filename, "mime": d.mime, "size_bytes": d.size_bytes,
                       "page_count": d.page_count, "injection_flags": d.injection_flags, "doc_type": d.doc_type} for d in docs],
        "recordings": [{"id": r.id, "chunk_index": r.chunk_index, "size_bytes": r.size_bytes,
                        "transcription_status": r.transcription_status, "consent_at": r.consent_at.isoformat()} for r in recs],
        "transcription": transcription.status(),
    }


@router.patch("/meetings/{meeting_id}")
def patch_meeting(meeting_id: int, body: MeetingPatch, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(m, k, v)
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "meeting.updated", "meeting", m.id, details=body.model_dump(exclude_none=True))
    return ser_meeting(m)


@router.delete("/meetings/{meeting_id}")
def delete_meeting(meeting_id: int, ctx: Ctx = Depends(get_ctx), db: Session = Depends(get_db)):
    """Deleting an important record is approval-required: this creates a request, it does not delete."""
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    a = create_approval(db, org_id=ctx.org_id, action_type="delete_record", title=f"Delete meeting \"{m.title}\"",
                        summary="Permanently deletes the meeting, its transcript, analysis and knowledge chunks.",
                        payload={"record_type": "meeting", "record_id": m.id, "title": m.title, "tool_calls": []},
                        target_type="meeting", target_id=m.id, department_id=m.department_id, requested_by=ctx.user_id,
                        risk_level="high")
    db.commit()
    return {"approval_id": a.id, "status": "pending_approval"}


@router.post("/meetings/{meeting_id}/transcript")
def put_transcript(meeting_id: int, body: TranscriptIn, ctx: Ctx = Depends(require("meetings.upload")),
                   db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    segs = parse_transcript(body.text)
    if not segs:
        raise HTTPException(status_code=422, detail="No transcript content found")
    t = _save_transcript(db, m, segs, "manual", body.text, ctx.user_id)
    flags = _flag_events(db, ctx, m, body.text, "transcript")
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "meeting.transcript_added", "meeting", m.id, details={"segments": len(segs)})
    return {"transcript_id": t.id, "segments": len(segs), "injection_flags": flags}


@router.post("/meetings/{meeting_id}/demo-transcript")
def demo_transcript(meeting_id: int, ctx: Ctx = Depends(require("meetings.upload")), db: Session = Depends(get_db)):
    """Loads the clearly-labelled fictional demo transcript (fixture). Not a transcription result."""
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    raw = (DEMO_DIR / "cx_steering_transcript.txt").read_text(encoding="utf-8")
    t = _save_transcript(db, m, parse_transcript(raw), "fixture", raw, ctx.user_id)
    db.commit()
    return {"transcript_id": t.id, "segments": len(t.segments), "source": "fixture",
            "notice": "Fictional demo transcript loaded from a fixture file — not produced by speech recognition."}


@router.patch("/meetings/{meeting_id}/segments/{segment_id}")
def correct_segment(meeting_id: int, segment_id: int, body: SegmentPatch, ctx: Ctx = Depends(require("meetings.review")),
                    db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    s = db.get(TranscriptSegment, segment_id)
    t = db.get(Transcript, s.transcript_id) if s else None
    if not s or not t or t.meeting_id != m.id:
        raise HTTPException(status_code=404, detail="Not found")
    old = s.text
    s.text = body.text
    if body.speaker_label is not None:
        s.speaker_label, s.speaker_verified = body.speaker_label or None, bool(body.speaker_label)  # human-confirmed
    s.flagged_injection = any(f.severity == "high" for f in scan(body.text))
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "transcript.corrected", "segment", s.id,
                 details={"meeting_id": m.id, "old_len": len(old), "new_len": len(body.text)})
    return {"ok": True}


async def _read_upload(file: UploadFile, limit_mb: int) -> bytes:
    data = await file.read(limit_mb * 1024 * 1024 + 1)
    return data


@router.post("/meetings/{meeting_id}/upload")
async def upload(meeting_id: int, file: UploadFile = File(...), consent: bool = Form(False),
                 ctx: Ctx = Depends(require("meetings.upload")), db: Session = Depends(get_db)):
    from app.config import get_settings
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    data = await _read_upload(file, get_settings().max_upload_mb)
    try:
        ext = validate_upload(file.filename or "", data, DOC_EXT | AUDIO_EXT)
    except UploadRejected as e:
        record_security_event(db, ctx.org_id, ctx.user_id, "upload_rejected", "low", f"Upload rejected: {e}",
                              {"meeting_id": m.id, "ext": Path(file.filename or "").suffix[:10]}, ctx.request_id)
        raise HTTPException(status_code=400, detail=f"Upload rejected: {e}")
    if ext in AUDIO_EXT:
        return _handle_audio(db, ctx, m, data, ext, 0, consent)
    path, sha = store_bytes(ctx.org_id, data, ext)
    try:
        ex = extract(file.filename, data)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Could not extract text: {type(e).__name__}")
    flags = _flag_events(db, ctx, m, ex.text, "document")
    doc = Document(org_id=ctx.org_id, meeting_id=m.id, title=Path(file.filename).stem[:300], filename=Path(file.filename).name[:300],
                   mime=file.content_type or "application/octet-stream", size_bytes=len(data), sha256=sha, storage_path=path,
                   doc_type="transcript" if ex.kind == "transcript" else "minutes", department_id=m.department_id,
                   access_scope=m.confidentiality if m.confidentiality != "restricted" else "restricted",
                   page_count=ex.page_count, injection_flags=flags, extracted_text=ex.text[:500_000], created_by=ctx.user_id)
    db.add(doc)
    db.flush()
    store.index_document(db, doc, ex.segments)
    used_as_transcript = False
    if ex.segments and (ex.kind == "transcript" or pipeline.current_transcript(db, m.id) is None):
        _save_transcript(db, m, ex.segments, "upload" if ex.kind == "transcript" else "document", ex.text, ctx.user_id)
        used_as_transcript = True
    m.source_type = "upload"
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "meeting.file_uploaded", "document", doc.id,
                 details={"meeting_id": m.id, "ext": ext, "size": len(data), "injection_flags": flags})
    return {"document_id": doc.id, "segments": len(ex.segments), "kind": ex.kind, "page_count": ex.page_count,
            "used_as_transcript": used_as_transcript, "injection_flags": flags}


def _handle_audio(db: Session, ctx: Ctx, m: Meeting, data: bytes, ext: str, chunk_index: int, consent: bool) -> dict:
    if not consent:
        raise HTTPException(status_code=400, detail="Recording consent confirmation is required")
    path, _ = store_bytes(ctx.org_id, data, ext)
    rec = Recording(org_id=ctx.org_id, meeting_id=m.id, chunk_index=chunk_index, storage_path=path,
                    mime=f"audio/{ext.lstrip('.')}", size_bytes=len(data), consent_confirmed_by=ctx.user_id)
    db.add(rec)
    db.flush()
    st = transcription.status()
    text = ""
    if st["available"]:
        try:
            prev = db.scalars(select(Recording).where(Recording.meeting_id == m.id, Recording.id != rec.id)).all()
            offset = sum(r.duration_sec or 0 for r in prev)
            segs = transcription.transcribe(path, ctx.org_id, offset)
            rec.transcript_text = "\n".join(s["text"] for s in segs)
            rec.duration_sec = (segs[-1]["end"] - offset) if segs else 0
            rec.transcription_status = "transcribed"
            text = rec.transcript_text
            # incremental: rebuild the recording transcript from all chunks transcribed so far
            all_recs = db.scalars(select(Recording).where(Recording.meeting_id == m.id, Recording.transcription_status == "transcribed")
                                  .order_by(Recording.chunk_index)).all()
            full = "\n".join(r.transcript_text for r in all_recs if r.transcript_text)
            if full.strip():
                segments = [Segment(i, line, None, language=detect_language(line)) for i, line in enumerate(full.split("\n")) if line.strip()]
                _save_transcript(db, m, segments, "recording", full, ctx.user_id)
        except Exception as e:
            rec.transcription_status = "failed"
            record_audit(db, ctx.org_id, ctx.user_id, "recording.transcription_failed", "recording", rec.id,
                         outcome="failed", details={"error": type(e).__name__})
    else:
        rec.transcription_status = "transcription_unavailable"
    m.source_type = "recording"
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "recording.uploaded", "recording", rec.id,
                 details={"meeting_id": m.id, "chunk": chunk_index, "size": len(data), "consent": True})
    return {"recording_id": rec.id, "transcription_status": rec.transcription_status, "text": text,
            "transcription": st}


@router.post("/meetings/{meeting_id}/recording-chunk")
async def recording_chunk(meeting_id: int, file: UploadFile = File(...), chunk_index: int = Form(0),
                          consent: bool = Form(False), ctx: Ctx = Depends(require("meetings.upload")),
                          db: Session = Depends(get_db)):
    from app.config import get_settings
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    data = await _read_upload(file, get_settings().max_upload_mb)
    try:
        ext = validate_upload(file.filename or "chunk.webm", data, AUDIO_EXT)
    except UploadRejected as e:
        raise HTTPException(status_code=400, detail=f"Upload rejected: {e}")
    return _handle_audio(db, ctx, m, data, ext, chunk_index, consent)


@router.post("/meetings/{meeting_id}/process")
def process(meeting_id: int, body: ProcessIn | None = None, sync: bool = False, ctx: Ctx = Depends(require("meetings.upload")),
            db: Session = Depends(get_db)):
    m = get_meeting(db, meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    active = db.scalar(select(WorkflowRun).where(WorkflowRun.meeting_id == m.id, WorkflowRun.status == "processing"))
    if active:
        raise HTTPException(status_code=409, detail="A workflow run is already processing this meeting")
    run = pipeline.start_run(db, m, ctx.user_id, force_rule_based=bool(body and body.force_rule_based))
    if sync:
        pipeline.execute_run(run.id)
    else:
        pipeline.run_in_background(run.id)
    return {"run_id": run.id, "status": "processing"}


def _get_run(db: Session, run_id: int, ctx: Ctx) -> WorkflowRun:
    run = get_owned(db, WorkflowRun, run_id, ctx)
    get_meeting(db, run.meeting_id, ctx)
    return run


@router.get("/workflow-runs/{run_id}")
def get_run(run_id: int, ctx: Ctx = Depends(require("meetings.read")), db: Session = Depends(get_db)):
    run = _get_run(db, run_id, ctx)
    return {"id": run.id, "status": run.status, "current_stage": run.current_stage, "stages": run.stages, "error": run.error,
            "meeting_id": run.meeting_id, "stage_order": pipeline.STAGES}


@router.post("/workflow-runs/{run_id}/retry")
def retry(run_id: int, from_stage: str | None = None, sync: bool = False, ctx: Ctx = Depends(require("meetings.upload")),
          db: Session = Depends(get_db)):
    run = _get_run(db, run_id, ctx)
    _can_edit_meeting(ctx, db.get(Meeting, run.meeting_id))
    if run.status == "processing":
        raise HTTPException(status_code=409, detail="Run is already processing")
    if from_stage and from_stage not in pipeline.AUTO_STAGES:
        raise HTTPException(status_code=422, detail="Unknown stage")
    if from_stage and from_stage in pipeline.AUTO_STAGES[pipeline.AUTO_STAGES.index("generate_project"):]:
        if db.scalar(select(Project.id).where(Project.source_meeting_id == run.meeting_id, Project.status.in_(["approved", "active"]))):
            raise HTTPException(status_code=409, detail="An approved project already exists for this meeting")
    pipeline.retry_run(db, run, from_stage)
    record_audit(db, ctx.org_id, ctx.user_id, "workflow.retried", "workflow_run", run.id, details={"from_stage": from_stage})
    if sync:
        pipeline.execute_run(run.id)
    else:
        pipeline.run_in_background(run.id)
    return {"ok": True}


@router.post("/workflow-runs/{run_id}/cancel")
def cancel(run_id: int, ctx: Ctx = Depends(require("meetings.upload")), db: Session = Depends(get_db)):
    run = _get_run(db, run_id, ctx)
    run.cancel_requested = True
    if run.status != "processing":
        run.status = "cancelled"
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, "workflow.cancelled", "workflow_run", run.id)
    return {"ok": True}


@router.patch("/items/{item_id}")
def review_item(item_id: int, body: ItemPatch, ctx: Ctx = Depends(require("meetings.review")), db: Session = Depends(get_db)):
    it = get_owned(db, ExtractedItem, item_id, ctx)
    m = get_meeting(db, it.meeting_id, ctx)
    _can_edit_meeting(ctx, m)
    if body.action == "accept":
        it.review_status = "accepted"
    elif body.action == "reject":
        it.review_status = "rejected"
    elif body.action == "reset":
        it.review_status, it.edited_text = "pending", None
    else:
        if not body.text:
            raise HTTPException(status_code=422, detail="text required")
        it.edited_text, it.review_status = body.text, "edited"
    it.reviewed_by = ctx.user_id
    if it.category == "decision" and it.review_status in ("accepted", "edited"):
        store.index_record(db, ctx.org_id, "decision", it.id, m.title, it.edited_text or it.text, meeting_id=m.id,
                           department_id=m.department_id, source_ref={"refs": it.source_refs[:3]},
                           source_date=m.meeting_date, access_scope=m.confidentiality)
    db.commit()
    record_audit(db, ctx.org_id, ctx.user_id, f"item.{body.action}", "extracted_item", it.id)
    return ser_item(it)


