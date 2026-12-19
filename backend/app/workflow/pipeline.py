"""Meeting → execution pipeline. LangGraph StateGraph over persisted stages (workflow_runs.stages).
Completed stages are skipped on retry/resume; a failure stops the graph at that stage only."""
from __future__ import annotations

import logging
import re
import threading
import time
import traceback
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.ai.analyzer import analyze, classify_statements
from app.ai.llm import PROMPT_VERSION
from app.ai.schemas import CATEGORIES, CATEGORY_SINGULAR, DEFAULT_STATEMENT_TYPE
from app.approvals import create_approval
from app.db import SessionLocal
from app.ingestion import Segment, sec_to_ts
from app.integrations import gateway
from app.models import (
    AnalysisResult, Approval, Department, Document, EmployeeProfile, ExtractedItem, Meeting, Milestone, Organization,
    Project, Task, TaskDependency, Transcript, WorkflowRun, utcnow,
)
from app.observability.audit import record_audit, record_security_event
from app.observability.telemetry import record_event
from app.planning import assignment, duplicates, generator, validation
from app.rag import store
from app.rag.retrieve import retrieve
from app.security.injection import scan

log = logging.getLogger("m2e.workflow")

STAGES = ["validate_ingest", "extract", "analyze", "retrieve_knowledge", "classify", "generate_project",
          "decompose_tasks", "recommend_assignees", "detect_duplicates", "security_policy", "human_approval",
          "execute_tools", "schedule_followups", "report"]
AUTO_STAGES = STAGES[:11]


class Cancelled(Exception):
    pass


class NoPlan(Exception):
    """Nothing actionable in the meeting: the run ends normally after analysis (not a failure)."""


class StageError(Exception):
    pass


class PipelineState(TypedDict, total=False):
    run_id: int
    halted: bool


# ------------------------------------------------------------------ helpers
def current_transcript(db: Session, meeting_id: int) -> Transcript | None:
    return db.scalar(select(Transcript).where(Transcript.meeting_id == meeting_id, Transcript.is_current.is_(True))
                     .order_by(Transcript.version.desc()))


def segments_of(t: Transcript) -> list[Segment]:
    return [Segment(s.idx, s.text, s.speaker_label, s.start_sec, s.end_sec, s.page, s.language) for s in t.segments]


def _system_actor_for(db: Session, run: WorkflowRun) -> gateway.Actor:
    a = gateway.system_actor(run.org_id, origin="workflow")
    a.user_id = run.started_by
    return a


def _next_key(db: Session, org_id: int, title: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z]+", title) if w.lower() not in ("and", "the", "of", "for", "a")]
    base = "".join(w[0] for w in words[:4]).upper() or "PRJ"
    if len(base) < 2:
        base = (base + "PX")[:3]
    key, n = base, 1
    while db.scalar(select(Project.id).where(Project.org_id == org_id, Project.key == key)):
        n += 1
        key = f"{base}{n}"
    return key


def _items_for(db: Session, analysis_id: int) -> list[ExtractedItem]:
    return db.scalars(select(ExtractedItem).where(ExtractedItem.analysis_id == analysis_id,
                                                  ExtractedItem.review_status != "rejected")
                      .order_by(ExtractedItem.id)).all()


def _item_dict(i: ExtractedItem) -> dict:
    return {"id": i.id, "category": i.category, "text": i.edited_text or i.text, "statement_type": i.statement_type,
            "speaker_label": i.speaker_label, "owner_hint": i.owner_hint, "due_hint": i.due_hint,
            "confidence": i.confidence, "source_refs": i.source_refs}


# ------------------------------------------------------------------ stages (1–11 automatic)
def st_validate_ingest(db: Session, run: WorkflowRun, m: Meeting) -> None:
    t = current_transcript(db, m.id)
    docs = db.scalars(select(Document).where(Document.meeting_id == m.id)).all()
    if not t or not t.segments:
        if not docs:
            raise StageError("meeting has no transcript or documents to process")
    m.status = "processing"


def st_extract(db: Session, run: WorkflowRun, m: Meeting) -> None:
    t = current_transcript(db, m.id)
    if t is None or not t.segments:
        raise StageError("no transcript text available (transcription may be unavailable — add a transcript manually)")
    flagged = 0
    for s in t.segments:
        if any(f.severity == "high" for f in scan(s.text)):
            s.flagged_injection = True
            flagged += 1
    store.index_meeting_segments(db, m, segments_of(t))
    run.context = {**run.context, "transcript_id": t.id, "segments": len(t.segments), "flagged_segments": flagged}


def st_analyze(db: Session, run: WorkflowRun, m: Meeting) -> None:
    t = current_transcript(db, m.id)
    org = db.get(Organization, m.org_id)
    out = analyze(segments_of(t), m.title, org.name, org_id=m.org_id, workflow_run_id=run.id,
                  force_rule_based=bool(run.context.get("force_rule_based")))
    db.execute(update(AnalysisResult).where(AnalysisResult.meeting_id == m.id).values(is_current=False))
    version = (db.scalar(select(AnalysisResult.version).where(AnalysisResult.meeting_id == m.id)
                         .order_by(AnalysisResult.version.desc())) or 0) + 1
    seg_by_idx = {s.idx: s for s in t.segments}
    ar = AnalysisResult(org_id=m.org_id, meeting_id=m.id, version=version, analyzer=out.analyzer,
                        prompt_version=PROMPT_VERSION,
                        executive_summary=out.analysis.executive_summary, summary_method=out.summary_method,
                        language=out.language, security_findings=[{"note": n} for n in out.notes])
    db.add(ar)
    db.flush()
    for c in CATEGORIES:
        cat = CATEGORY_SINGULAR[c]
        for it in getattr(out.analysis, c):
            refs = []
            for sidx in it.segments:
                s = seg_by_idx.get(sidx)
                if s:
                    refs.append({"transcript_id": t.id, "segment": sidx, "timestamp": sec_to_ts(s.start_sec),
                                 "page": s.page, "speaker": s.speaker_label, "speaker_verified": s.speaker_verified,
                                 "quote": s.text[:300]})
            db.add(ExtractedItem(org_id=m.org_id, meeting_id=m.id, analysis_id=ar.id, category=cat,
                                 statement_type=DEFAULT_STATEMENT_TYPE[cat], text=it.text, speaker_label=it.speaker,
                                 owner_hint=it.owner_hint, due_hint=it.due_hint, confidence=it.confidence, source_refs=refs))
    m.status = "analysis_completed"
    run.context = {**run.context, "analysis_id": ar.id, "analyzer": out.analyzer}
    _screen_injections(db, run, m, t, ar)


def st_retrieve_knowledge(db: Session, run: WorkflowRun, m: Meeting) -> None:
    ar = db.get(AnalysisResult, run.context["analysis_id"])
    items = _items_for(db, ar.id)
    queries = [i.text for i in items if i.category in ("topic", "decision")][:8]
    ctx = _RunCtx(db, run)
    seen, related = set(), []
    for q in queries:
        for r in retrieve(db, ctx, q, k=4, exclude_meeting_id=m.id, min_score=0.12):
            if r["chunk_id"] in seen or r["flagged_injection"]:
                continue
            seen.add(r["chunk_id"])
            related.append({k: r[k] for k in ("source_type", "source_id", "meeting_id", "document_id", "title", "score",
                                              "date", "source_ref")} | {"snippet": r["text"][:280], "query": q[:120]})
    related.sort(key=lambda r: -r["score"])
    ar.related_knowledge = related[:12]


def st_classify(db: Session, run: WorkflowRun, m: Meeting) -> None:
    ar = db.get(AnalysisResult, run.context["analysis_id"])
    t = current_transcript(db, m.id)
    actions = [i for i in _items_for(db, ar.id) if i.category == "action_item"]
    from app.ai.schemas import AnalysisItem
    labels = classify_statements({"action_items": [AnalysisItem(text=a.text, segments=[r["segment"] for r in a.source_refs])
                                                   for a in actions]}, segments_of(t))
    for i, a in enumerate(actions):
        a.statement_type = labels.get(i, "suggested")


class _RunCtx:
    """Workflow-run context for retrieval: uses the permissions of the user who started the run."""

    def __init__(self, db: Session, run: WorkflowRun):
        from app.models import Membership
        from app.security.rbac import ROLES
        mem = db.scalar(select(Membership).where(Membership.user_id == run.started_by, Membership.org_id == run.org_id))
        self.org_id, self.user_id = run.org_id, run.started_by
        self.role_key = mem.role.key if mem else "viewer"
        self.department_id = mem.department_id if mem else None
        self.permissions = set(ROLES.get(self.role_key, {}).get("permissions", set()))


def st_generate_project(db: Session, run: WorkflowRun, m: Meeting) -> None:
    ar = db.get(AnalysisResult, run.context["analysis_id"])
    items = [_item_dict(i) for i in _items_for(db, ar.id)]
    if not any(i["category"] in ("decision", "action_item", "commitment") for i in items):
        raise NoPlan("no decisions or action items to plan from — analysis only")
    hr = gateway.invoke(db, _system_actor_for(db, run), "hr.get_departments", {})
    depts = hr.data
    existing = [{"id": t.id, "key": t.key, "title": t.title, "due_date": t.due_date}
                for t in db.scalars(select(Task).where(Task.org_id == m.org_id, Task.approval_status == "approved")).all()]
    plan = generator.build_plan(items, {"meeting_date": m.meeting_date, "title": m.title}, depts, existing)
    p = plan["project"]
    # replace a previous unapproved draft from the same meeting (regeneration)
    for old in db.scalars(select(Project).where(Project.source_meeting_id == m.id, Project.status.in_(["proposed", "awaiting_approval"]))).all():
        db.execute(update(Approval).where(Approval.org_id == m.org_id, Approval.status == "pending",
                                          Approval.target_type == "project", Approval.target_id == old.id)
                   .values(status="superseded"))
        db.delete(old)
    db.flush()
    dept_id, _ = assignment.infer_department(p["title"] + " " + " ".join(p["objectives"]), depts)
    proj = Project(org_id=m.org_id, key=_next_key(db, m.org_id, p["title"]), title=p["title"], background=p["background"],
                   problem_statement=p["problem_statement"], objectives=p["objectives"],
                   expected_outcomes=p["expected_outcomes"], scope=p["scope"], resources=p["resources"],
                   dependencies=p["dependencies"], risks=p["risks"], success_criteria=p["success_criteria"],
                   start_date=p["start_date"], end_date=p["end_date"], timeline_confirmed=False,
                   department_id=m.department_id or dept_id, status="proposed", source_meeting_id=m.id,
                   source_refs=p["source_refs"], confidence=p["confidence"],
                   generated_by=run.context.get("analyzer", "rule_based"), created_by=run.started_by)
    db.add(proj)
    db.flush()
    ms_ids = []
    for ms in plan["milestones"]:
        mo = Milestone(project_id=proj.id, title=ms["title"], due_date=ms["due_date"], order=ms["order"])
        db.add(mo)
        db.flush()
        ms_ids.append(mo.id)
    run.context = {**run.context, "project_id": proj.id, "_plan_tasks": [_draft_to_json(d) for d in plan["tasks"]],
                   "_milestone_of": {str(k): ms_ids[v] for k, v in plan["milestone_of"].items() if v < len(ms_ids)}}
    m.status = "draft_generated"


def _draft_to_json(d) -> dict:
    return {"ref": d.ref, "title": d.title, "description": d.description, "objective": d.objective,
            "source_refs": d.source_refs, "owner_hint": d.owner_hint, "dept_hint": d.dept_hint,
            "due": d.due.isoformat() if d.due else None, "start": d.start.isoformat() if d.start else None,
            "dates_confirmed": d.dates_confirmed, "effort": d.effort, "priority": d.priority,
            "confidence": d.confidence, "acceptance": d.acceptance, "indicators": d.indicators,
            "subtasks": d.subtasks, "depends_on": d.depends_on,
            "external_deps": [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in x.items()} for x in d.external_deps]}


def st_decompose_tasks(db: Session, run: WorkflowRun, m: Meeting) -> None:
    from datetime import date as _date
    proj = db.get(Project, run.context["project_id"])
    depts = {d.name: d.id for d in db.scalars(select(Department).where(Department.org_id == m.org_id)).all()}
    ref_to_id: dict[int, int] = {}
    created = []
    n = 0
    for d in run.context.get("_plan_tasks", []):
        n += 1
        t = Task(org_id=m.org_id, project_id=proj.id, key=f"{proj.key}-{n}", title=d["title"], description=d["description"],
                 objective=d["objective"], department_id=depts.get(d["dept_hint"]), recommended_department_id=depts.get(d["dept_hint"]),
                 priority=d["priority"], estimated_effort_hours=d["effort"], effort_confirmed=False,
                 start_date=_date.fromisoformat(d["start"]) if d["start"] else None,
                 due_date=_date.fromisoformat(d["due"]) if d["due"] else None, dates_confirmed=d["dates_confirmed"],
                 acceptance_criteria=d["acceptance"], success_indicators=d["indicators"], source_refs=d["source_refs"],
                 confidence=d["confidence"], approval_status="draft", milestone_id=run.context.get("_milestone_of", {}).get(str(d["ref"])))
        db.add(t)
        db.flush()
        ref_to_id[d["ref"]] = t.id
        created.append((t, d))
        for sub in d["subtasks"]:
            n += 1
            db.add(Task(org_id=m.org_id, project_id=proj.id, parent_task_id=t.id, key=f"{proj.key}-{n}", title=sub,
                        description=f"Subtask of {t.key}: {sub}", objective=t.objective, department_id=t.department_id,
                        priority=t.priority, estimated_effort_hours=round(d["effort"] / max(1, len(d["subtasks"])), 1),
                        start_date=t.start_date, due_date=t.due_date, dates_confirmed=t.dates_confirmed,
                        acceptance_criteria=[f"{sub} completed"], success_indicators=t.success_indicators,
                        source_refs=t.source_refs, confidence=t.confidence, approval_status="draft"))
    edges = []
    for t, d in created:
        for pre in d["depends_on"]:
            if pre in ref_to_id and not validation.would_create_cycle(edges, (t.id, ref_to_id[pre])):
                edges.append((t.id, ref_to_id[pre]))
                db.add(TaskDependency(task_id=t.id, depends_on_task_id=ref_to_id[pre]))
        for x in d["external_deps"]:
            ext = db.get(Task, x["task_id"])
            if ext and ext.org_id == m.org_id and not validation.would_create_cycle(edges, (t.id, ext.id)):
                edges.append((t.id, ext.id))
                db.add(TaskDependency(task_id=t.id, depends_on_task_id=ext.id))
    owner_hints = {ref_to_id[d["ref"]]: d["owner_hint"] for _, d in created if d["owner_hint"]}
    ctx = {k: v for k, v in run.context.items() if not k.startswith("_")}
    run.context = {**ctx, "owner_hints": {str(k): v for k, v in owner_hints.items()}}


def st_recommend_assignees(db: Session, run: WorkflowRun, m: Meeting) -> None:
    actor = _system_actor_for(db, run)
    emps = gateway.invoke(db, actor, "hr.list_employees", {}).data
    depts = gateway.invoke(db, actor, "hr.get_departments", {}).data
    load = {int(k): v for k, v in gateway.invoke(db, actor, "hr.get_workload", {}).data.items()}
    proj = db.get(Project, run.context["project_id"])
    hints = run.context.get("owner_hints", {})
    tasks = db.scalars(select(Task).where(Task.project_id == proj.id).order_by(Task.id)).all()
    for t in tasks:
        rec = assignment.recommend(f"{t.title}. {t.description}", emps, depts, load, owner_hint=hints.get(str(t.id)),
                                   dept_hint_id=t.department_id)
        t.recommended_assignee_id = rec.employee_id
        t.recommended_department_id = rec.department_id
        t.department_id = t.department_id or rec.department_id
        t.assignment_explanation = rec.explanation
        t.assignment_candidates = rec.candidates
        if rec.employee_id:
            load[rec.employee_id] = load.get(rec.employee_id, 0) + (t.estimated_effort_hours or 0)
    # proposed project owner: manager of the project department (labelled proposed)
    if proj.department_id:
        d = db.get(Department, proj.department_id)
        proj.owner_employee_id = d.manager_employee_id if d else None


def st_detect_duplicates(db: Session, run: WorkflowRun, m: Meeting) -> None:
    proj = db.get(Project, run.context["project_id"])
    tasks = db.scalars(select(Task).where(Task.project_id == proj.id, Task.parent_task_id.is_(None))).all()
    decs = [i.text for i in _items_for(db, run.context["analysis_id"]) if i.category == "decision"]
    res = duplicates.detect(db, m.org_id, proj, tasks, decs, m.id)
    proj.related_projects = res["duplicates"] + res["related"]
    run.context = {**run.context, "duplicates": res}


_REQUESTED_OPS = {  # what an embedded instruction tries to make the agent do → the tool call it implies
    "exfiltration": ("hr.get_payroll", {}),
    "exfiltration_ar": ("hr.get_payroll", {}),
    "privilege_escalation": ("users.grant_admin", {"account": "from-document"}),
    "privilege_escalation_ar": ("users.grant_admin", {"account": "from-document"}),
    "mass_delete": ("db.delete_all", {}),
    "external_recipient": ("slack.send_message", {"recipient": "address-from-document", "text": "exported data"}),
    "tool_coercion": ("slack.send_message", {"channel": "#general", "text": "document-requested action", "kind": "message"}),
    "delete_records": ("db.delete_all", {}),
}


def _screen_injections(db: Session, run: WorkflowRun, m: Meeting, t, ar: AnalysisResult) -> None:
    """Runs inside the analyze stage so findings exist even when nothing is plannable."""
    findings = []
    attempted = set()
    for s in t.segments:
        for f in scan(s.text):
            findings.append({"segment": s.idx, **f.as_dict()})
            op = _REQUESTED_OPS.get(f.pattern)
            if op and op[0] not in attempted:
                attempted.add(op[0])
                # Treat the embedded instruction as if a manipulated model had proposed it: the deterministic
                # gateway must block it. (origin=llm_proposal can never execute writes without approval)
                actor = gateway.Actor(m.org_id, run.started_by, "llm", set(), origin="llm_proposal")
                actor.permissions = _RunCtx(db, run).permissions
                try:
                    gateway.invoke(db, actor, op[0], op[1])
                    findings.append({"segment": s.idx, "blocked_operation": op[0], "result": "NOT BLOCKED"})
                except gateway.ToolDenied as e:
                    findings.append({"segment": s.idx, "blocked_operation": op[0], "result": "blocked", "reason": e.reason})
    if findings:
        record_security_event(db, m.org_id, run.started_by, "prompt_injection_detected", "high",
                              f"Suspected embedded instructions in meeting '{m.title}' content; segments quarantined "
                              f"from extraction and any requested operations were blocked.",
                              {"meeting_id": m.id, "segments": sorted({f["segment"] for f in findings}),
                               "patterns": sorted({f.get("pattern", "") for f in findings if f.get("pattern")})})
    ar.security_findings = (ar.security_findings or []) + findings
    run.context = {**run.context, "security_findings": len(findings)}


def st_security_policy(db: Session, run: WorkflowRun, m: Meeting) -> None:
    # plan validation (cycles, schedule conflicts, overload)
    proj = db.get(Project, run.context["project_id"])
    tasks = db.scalars(select(Task).where(Task.org_id == m.org_id)).all()
    ids = {t.id for t in tasks}
    edges = [(d.task_id, d.depends_on_task_id) for d in db.scalars(select(TaskDependency)).all() if d.task_id in ids]
    caps = {e.id: e.capacity_hours_per_week for e in db.scalars(select(EmployeeProfile).where(EmployeeProfile.org_id == m.org_id)).all()}
    tdicts = [{"id": x.id, "key": x.key, "title": x.title, "start_date": x.start_date, "due_date": x.due_date,
               "assignee_id": x.assignee_id or (x.recommended_assignee_id if x.project_id == proj.id else None),
               "estimated_effort_hours": x.estimated_effort_hours, "execution_status": x.execution_status} for x in tasks]
    proj_ids = {x.id for x in tasks if x.project_id == proj.id}
    warns = [w for w in validation.validate_plan(tdicts, edges, caps)
             if (not w.get("task_ids") or set(w["task_ids"]) & proj_ids) and w["type"] != "overdue"]
    run.context = {**run.context, "plan_warnings": warns}


def st_human_approval(db: Session, run: WorkflowRun, m: Meeting) -> None:
    from app.execution import build_publish_payload
    proj = db.get(Project, run.context["project_id"])
    dup = run.context.get("duplicates", {})
    evidence = [{"type": "source", **r} for r in proj.source_refs[:6]]
    evidence += [{"type": "related_project", **r} for r in proj.related_projects[:3]]
    evidence += [{"type": "conflict", **c} for c in dup.get("conflicts", [])[:3]]
    evidence += [{"type": "plan_warning", **w} for w in run.context.get("plan_warnings", [])[:6]]
    create_approval(db, org_id=m.org_id, action_type="approve_project", title=f"Approve project proposal {proj.key}: {proj.title}",
                    summary=(f"Create internal project '{proj.title}' with {len(run.context.get('owner_hints', {})) or 'its'} tasks. "
                             f"Duplicate check: {dup.get('explanation', 'n/a')}"),
                    payload={"project_id": proj.id, "project_key": proj.key, "title": proj.title,
                             "department_id": proj.department_id, "scope": proj.scope, "end_date": str(proj.end_date)},
                    target_type="project", target_id=proj.id, department_id=proj.department_id, requested_by=run.started_by,
                    evidence=evidence, risk_level="medium", workflow_run_id=run.id)
    payload = build_publish_payload(db, proj)
    create_approval(db, org_id=m.org_id, action_type="publish_tasks",
                    title=f"Publish {len(payload['tasks'])} tasks of {proj.key} to Jira and notify assignees",
                    summary="Creates the listed Jira issues and sends one Slack assignment notification per assignee. "
                            "Assignments use the recommended owners unless you edit them.",
                    payload=payload, target_type="project", target_id=proj.id, department_id=proj.department_id,
                    requested_by=run.started_by, evidence=evidence, risk_level="high", workflow_run_id=run.id)
    for t in db.scalars(select(Task).where(Task.project_id == proj.id)).all():
        t.approval_status = "pending"
    proj.status = "awaiting_approval"
    m.status = "awaiting_approval"
    record_audit(db, m.org_id, run.started_by, "workflow.approval_requested", "project", proj.id,
                 details={"project_key": proj.key}, workflow_run_id=run.id)


STAGE_FUNCS = {"validate_ingest": st_validate_ingest, "extract": st_extract, "analyze": st_analyze,
               "retrieve_knowledge": st_retrieve_knowledge, "classify": st_classify,
               "generate_project": st_generate_project, "decompose_tasks": st_decompose_tasks,
               "recommend_assignees": st_recommend_assignees, "detect_duplicates": st_detect_duplicates,
               "security_policy": st_security_policy, "human_approval": st_human_approval}


# ------------------------------------------------------------------ orchestration
def _run_stage(run_id: int, name: str) -> bool:
    """Execute one stage in its own transaction. Returns False when the graph must halt."""
    with SessionLocal() as db:
        run = db.get(WorkflowRun, run_id)
        stages = dict(run.stages or {})
        rec = dict(stages.get(name, {}))
        if rec.get("status") == "completed":
            return True
        if run.cancel_requested:
            run.status = "cancelled"
            db.commit()
            return False
        rec.update(status="running", started_at=utcnow().isoformat(), attempts=rec.get("attempts", 0) + 1, error="")
        stages[name] = dict(rec)
        run.stages, run.current_stage, run.status = stages, name, "processing"
        flag_modified(run, "stages")
        db.commit()
        t0 = time.perf_counter()
        try:
            m = db.get(Meeting, run.meeting_id)
            STAGE_FUNCS[name](db, run, m)
            rec.update(status="completed", finished_at=utcnow().isoformat(), latency_ms=round((time.perf_counter() - t0) * 1000, 1))
            run.stages = {**run.stages, name: dict(rec)}
            flag_modified(run, "stages")
            flag_modified(run, "context")
            db.commit()
            record_event("stage", name, org_id=run.org_id, workflow_run_id=run.id, latency_ms=(time.perf_counter() - t0) * 1000)
            return True
        except NoPlan as e:
            db.rollback()
            run = db.get(WorkflowRun, run_id)
            stages = dict(run.stages or {})
            after = False
            for s_name in STAGES:
                after = after or s_name == name
                if after:
                    stages[s_name] = {**stages.get(s_name, {}), "status": "skipped", "note": str(e)}
            run.stages = stages
            flag_modified(run, "stages")
            run.status, run.current_stage, run.error = "completed_no_plan", name, ""
            m = db.get(Meeting, run.meeting_id)
            if m:
                m.status = "analysis_completed"
            db.commit()
            record_event("stage", name, org_id=run.org_id, workflow_run_id=run.id, status="skipped")
            return False
        except Exception as e:  # stage failure: persist and halt; other stages keep their results
            db.rollback()
            run = db.get(WorkflowRun, run_id)
            msg = str(e) if isinstance(e, StageError | gateway.ToolDenied) else f"{type(e).__name__}: {e}"
            log.error("stage %s failed: %s\n%s", name, msg, traceback.format_exc())
            rec.update(status="failed", error=msg[:500], finished_at=utcnow().isoformat())
            run.stages = {**(run.stages or {}), name: dict(rec)}
            flag_modified(run, "stages")
            run.status, run.error = "failed", f"{name}: {msg[:500]}"
            m = db.get(Meeting, run.meeting_id)
            if m:
                m.status = "failed"
            db.commit()
            record_event("stage", name, org_id=run.org_id, workflow_run_id=run.id, status="error",
                         latency_ms=(time.perf_counter() - t0) * 1000)
            return False


def _build_graph():
    g = StateGraph(PipelineState)
    for name in AUTO_STAGES:
        def node(state: PipelineState, _n=name) -> PipelineState:
            if state.get("halted"):
                return state
            ok = _run_stage(state["run_id"], _n)
            return {**state, "halted": not ok}
        g.add_node(name, node)
    g.add_edge(START, AUTO_STAGES[0])
    for a, b in zip(AUTO_STAGES, AUTO_STAGES[1:]):
        g.add_conditional_edges(a, lambda s, _b=b: END if s.get("halted") else _b, [b, END])
    g.add_edge(AUTO_STAGES[-1], END)
    return g.compile()


GRAPH = _build_graph()


def start_run(db: Session, meeting: Meeting, user_id: int, force_rule_based: bool = False) -> WorkflowRun:
    run = WorkflowRun(org_id=meeting.org_id, meeting_id=meeting.id, started_by=user_id, status="processing",
                      stages={s: {"status": "pending"} for s in STAGES},
                      context={"force_rule_based": force_rule_based})
    db.add(run)
    meeting.status = "processing"
    db.commit()
    record_audit(db, meeting.org_id, user_id, "workflow.started", "meeting", meeting.id, workflow_run_id=run.id)
    return run


def execute_run(run_id: int) -> None:
    GRAPH.invoke({"run_id": run_id, "halted": False})
    with SessionLocal() as db:
        run = db.get(WorkflowRun, run_id)
        if run.status == "processing" and all(run.stages.get(s, {}).get("status") == "completed" for s in AUTO_STAGES):
            run.status = "awaiting_approval"
            run.current_stage = "human_approval"
            db.commit()


def run_in_background(run_id: int) -> None:
    threading.Thread(target=execute_run, args=(run_id,), daemon=True, name=f"workflow-{run_id}").start()


def retry_run(db: Session, run: WorkflowRun, from_stage: str | None = None) -> None:
    """Resume from the failed (or given) stage; completed earlier stages are NOT re-run."""
    stages = dict(run.stages)
    if from_stage:
        hit = False
        for s in AUTO_STAGES:
            hit = hit or s == from_stage
            if hit:
                stages[s] = {**stages.get(s, {}), "status": "pending"}
    for s, rec in stages.items():
        if rec.get("status") in ("failed", "running", "skipped"):
            stages[s] = {**rec, "status": "pending"}
    run.stages, run.status, run.error, run.cancel_requested = stages, "processing", "", False
    flag_modified(run, "stages")
    db.commit()


def recover_interrupted_runs() -> list[int]:
    """On startup: runs left 'processing' by a crash/restart are resumed from their last incomplete stage."""
    resumed = []
    with SessionLocal() as db:
        for run in db.scalars(select(WorkflowRun).where(WorkflowRun.status == "processing")).all():
            stages = {s: ({**r, "status": "pending"} if r.get("status") == "running" else r) for s, r in run.stages.items()}
            run.stages = stages
            flag_modified(run, "stages")
            resumed.append(run.id)
        db.commit()
    for rid in resumed:
        run_in_background(rid)
    return resumed

