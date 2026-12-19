"""Reliability tests (spec §22): failures degrade visibly, retries are idempotent, runs resume."""
import dataclasses
import datetime
import time

from app import db as dbmod
from app.ai import analyzer, llm
from app.ingestion import parse_transcript
from app.integrations import gateway, tools
from app.models import WorkflowRun
from app.workflow import pipeline
from tests.conftest import DEMO_TRANSCRIPT, create_processed_meeting


def _new_meeting(c, title="Reliability check"):
    return c.post("/api/meetings", json={"title": title, "meeting_date": datetime.date.today().isoformat()}).json()["id"]


def test_failed_transcription_is_reported_not_faked(client_for):
    c = client_for("organizer@nahda.example")
    mid = _new_meeting(c)
    wav = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64
    r = c.post(f"/api/meetings/{mid}/upload", files={"file": ("rec.wav", wav, "audio/wav")}, data={"consent": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transcription_status"] == "transcription_unavailable" and body["text"] == ""
    # processing without any transcript fails at extract with a clear, actionable error
    r = c.post(f"/api/meetings/{mid}/process?sync=true").json()
    run = c.get(f"/api/workflow-runs/{r['run_id']}").json()
    assert run["status"] == "failed" and "transcript" in run["error"]
    # recovery: add a manual transcript and retry the same run — earlier completed stages are kept
    c.post(f"/api/meetings/{mid}/transcript", json={"text": DEMO_TRANSCRIPT})
    assert c.post(f"/api/workflow-runs/{r['run_id']}/retry?sync=true").status_code == 200
    run = c.get(f"/api/workflow-runs/{r['run_id']}").json()
    assert run["status"] == "awaiting_approval", run


def test_unavailable_llm_falls_back_to_labelled_deterministic_analyzer(monkeypatch):
    monkeypatch.setattr(llm, "ollama_status", lambda force=False: (False, []))
    segs = parse_transcript(DEMO_TRANSCRIPT)
    out = analyzer.analyze(segs, "CX", "Nahda")
    assert out.analyzer == "rule_based"
    assert any("not AI inference" in n for n in out.notes)
    assert out.analysis.decisions


def test_invalid_model_output_is_rejected_and_falls_back(monkeypatch):
    monkeypatch.setattr(llm, "ollama_status", lambda force=False: (True, ["qwen2.5:3b"]))
    calls = []

    def bad(*a, **k):
        calls.append(1)
        return {"decisions": [{"text": "Fabricated decision", "segments": [999]}], "executive_summary": 7}
    monkeypatch.setattr(llm, "chat_json", bad)
    segs = parse_transcript(DEMO_TRANSCRIPT)
    out = analyzer.analyze(segs, "CX", "Nahda")
    assert len(calls) == 2  # one repair attempt, then deterministic fallback
    assert out.analyzer == "rule_based"
    assert "deterministic fallback" in out.notes[0]
    assert not any(d.text == "Fabricated decision" for d in out.analysis.decisions)


def test_llm_items_without_valid_citations_are_dropped(monkeypatch):
    monkeypatch.setattr(llm, "ollama_status", lambda force=False: (True, ["qwen2.5:3b"]))
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {
        "executive_summary": "Summary.",
        "decisions": [{"text": "Launch the knowledge center", "segments": [1]},
                      {"text": "Invented decision", "segments": [4242]}]})
    out = analyzer.analyze(parse_transcript(DEMO_TRANSCRIPT), "CX", "Nahda")
    assert out.analyzer.startswith("ollama:")
    assert [d.text for d in out.analysis.decisions] == ["Launch the knowledge center"]
    assert any("dropped" in n for n in out.notes)


def test_integration_timeout(client_for, monkeypatch):
    class Hanging:
        threaded = True

        def __init__(self, *a):
            pass

        def search_issues(self, **kw):
            time.sleep(2)
            return []
    monkeypatch.setattr(gateway, "get_adapter", lambda db, org, provider, mode: Hanging())
    monkeypatch.setitem(tools.REGISTRY, "jira.search_issues",
                        dataclasses.replace(tools.REGISTRY["jira.search_issues"], timeout_s=0.2))
    c = client_for("layla@nahda.example")
    t0 = time.perf_counter()
    r = c.post("/api/integrations/tools/jira.search_issues", json={"args": {"query": "portal"}})
    assert r.status_code == 502 and "timeout" in r.json()["detail"]
    assert time.perf_counter() - t0 < 1.5


def test_connected_mode_without_credentials_fails_safely(client_for):
    admin = client_for("admin@nahda.example")
    assert admin.patch("/api/integrations/jira", json={"mode": "connected"}).status_code == 200
    c = client_for("layla@nahda.example")
    r = c.post("/api/integrations/tools/jira.search_issues", json={"args": {"query": "portal"}})
    assert r.status_code == 502 and "unavailable" in r.json()["detail"]


def test_duplicate_execution_is_prevented(client_for):
    organizer = client_for("organizer@nahda.example")
    ops = next(d["id"] for d in organizer.get("/api/departments").json() if d["name"] == "Operations")
    create_processed_meeting(organizer, department_id=ops)
    mgr = client_for("layla@nahda.example")
    aps = {a["action_type"]: a for a in mgr.get("/api/approvals?status=pending").json()}
    mgr.post(f"/api/approvals/{aps['approve_project']['id']}/decide", json={"decision": "approve"})
    assert mgr.post(f"/api/approvals/{aps['publish_tasks']['id']}/decide", json={"decision": "approve"}).status_code == 200
    n_issues = len(mgr.get("/api/integrations/jira/issues").json())
    n_msgs = len(mgr.get("/api/integrations/slack/messages").json())
    assert mgr.post(f"/api/approvals/{aps['publish_tasks']['id']}/execute").status_code == 409
    assert mgr.post(f"/api/approvals/{aps['publish_tasks']['id']}/decide", json={"decision": "approve"}).status_code == 409
    assert len(mgr.get("/api/integrations/jira/issues").json()) == n_issues
    assert len(mgr.get("/api/integrations/slack/messages").json()) == n_msgs


def test_partial_execution_failure_then_idempotent_retry(client_for, monkeypatch):
    organizer = client_for("organizer@nahda.example")
    ops = next(d["id"] for d in organizer.get("/api/departments").json() if d["name"] == "Operations")
    create_processed_meeting(organizer, department_id=ops)
    mgr = client_for("layla@nahda.example")
    aps = {a["action_type"]: a for a in mgr.get("/api/approvals?status=pending").json()}
    mgr.post(f"/api/approvals/{aps['approve_project']['id']}/decide", json={"decision": "approve"})
    n_tasks = len(aps["publish_tasks"]["payload"]["tasks"])

    from app.integrations import adapters
    orig = adapters.DemoJira.create_issue
    count = {"n": 0}

    def flaky(self, **kw):
        count["n"] += 1
        if count["n"] == 3:
            raise RuntimeError("simulated Jira 503")
        return orig(self, **kw)
    monkeypatch.setattr(adapters.DemoJira, "create_issue", flaky)
    r = mgr.post(f"/api/approvals/{aps['publish_tasks']['id']}/decide", json={"decision": "approve"})
    assert r.status_code == 200
    ap = mgr.get(f"/api/approvals/{aps['publish_tasks']['id']}").json()
    assert ap["status"] == "failed"
    monkeypatch.setattr(adapters.DemoJira, "create_issue", orig)
    r = mgr.post(f"/api/approvals/{aps['publish_tasks']['id']}/execute")
    assert r.status_code == 200, r.text
    ap = mgr.get(f"/api/approvals/{aps['publish_tasks']['id']}").json()
    assert ap["status"] == "executed"
    app_issues = [i for i in mgr.get("/api/integrations/jira/issues").json() if i["origin"] == "app"]
    assert len(app_issues) == n_tasks  # no duplicates from the retry


def test_stage_failure_and_retry_from_stage(client_for, monkeypatch):
    c = client_for("organizer@nahda.example")
    orig = pipeline.STAGE_FUNCS["detect_duplicates"]

    def boom(db, run, m):
        raise pipeline.StageError("duplicate detector crashed")
    monkeypatch.setitem(pipeline.STAGE_FUNCS, "detect_duplicates", boom)
    mid = _new_meeting(c)
    c.post(f"/api/meetings/{mid}/transcript", json={"text": DEMO_TRANSCRIPT})
    run_id = c.post(f"/api/meetings/{mid}/process?sync=true").json()["run_id"]
    run = c.get(f"/api/workflow-runs/{run_id}").json()
    assert run["status"] == "failed" and run["stages"]["detect_duplicates"]["status"] == "failed"
    assert run["stages"]["generate_project"]["status"] == "completed"
    attempts_before = run["stages"]["analyze"]["attempts"]
    monkeypatch.setitem(pipeline.STAGE_FUNCS, "detect_duplicates", orig)
    assert c.post(f"/api/workflow-runs/{run_id}/retry?sync=true").status_code == 200
    run = c.get(f"/api/workflow-runs/{run_id}").json()
    assert run["status"] == "awaiting_approval"
    assert run["stages"]["analyze"]["attempts"] == attempts_before  # earlier stages not re-run
    assert run["stages"]["detect_duplicates"]["attempts"] == 2


def test_restart_recovery_resumes_interrupted_run(client_for, monkeypatch):
    c = client_for("organizer@nahda.example")
    mid = _new_meeting(c)
    c.post(f"/api/meetings/{mid}/transcript", json={"text": DEMO_TRANSCRIPT})
    # simulate a crash: run left 'processing' with a stage stuck 'running'
    with dbmod.SessionLocal() as s:
        from app.models import Meeting
        m = s.get(Meeting, mid)
        run = pipeline.start_run(s, m, m.organizer_user_id)
        run_id = run.id
    for st in pipeline.AUTO_STAGES[:3]:
        pipeline._run_stage(run_id, st)
    with dbmod.SessionLocal() as s:
        r = s.get(WorkflowRun, run_id)
        r.stages = {**r.stages, "retrieve_knowledge": {"status": "running", "attempts": 1}}
        r.status = "processing"
        s.commit()
    started = []
    monkeypatch.setattr(pipeline, "run_in_background", lambda rid: (started.append(rid), pipeline.execute_run(rid)))
    assert pipeline.recover_interrupted_runs() == [run_id] == started
    run = c.get(f"/api/workflow-runs/{run_id}").json()
    assert run["status"] == "awaiting_approval"
    assert run["stages"]["analyze"]["attempts"] == 1


def test_cancel_stops_run(client_for):
    c = client_for("organizer@nahda.example")
    mid = _new_meeting(c)
    c.post(f"/api/meetings/{mid}/transcript", json={"text": DEMO_TRANSCRIPT})
    with dbmod.SessionLocal() as s:
        from app.models import Meeting
        m = s.get(Meeting, mid)
        run_id = pipeline.start_run(s, m, m.organizer_user_id).id
    assert c.post(f"/api/workflow-runs/{run_id}/cancel").status_code == 200
    pipeline.execute_run(run_id)
    run = c.get(f"/api/workflow-runs/{run_id}").json()
    assert run["status"] == "cancelled"


def test_database_error_in_stage_fails_run_cleanly(client_for, monkeypatch):
    from sqlalchemy.exc import OperationalError
    c = client_for("organizer@nahda.example")

    def db_down(db, run, m):
        raise OperationalError("SELECT 1", {}, Exception("database is locked"))
    monkeypatch.setitem(pipeline.STAGE_FUNCS, "retrieve_knowledge", db_down)
    mid = _new_meeting(c)
    c.post(f"/api/meetings/{mid}/transcript", json={"text": DEMO_TRANSCRIPT})
    run_id = c.post(f"/api/meetings/{mid}/process?sync=true").json()["run_id"]
    run = c.get(f"/api/workflow-runs/{run_id}").json()
    assert run["status"] == "failed" and "OperationalError" in run["error"]
    assert run["stages"]["analyze"]["status"] == "completed"  # analysis persisted
    assert c.get(f"/api/meetings/{mid}").json()["items"]


def test_meeting_without_actions_completes_without_plan(client_for):
    c = client_for("organizer@nahda.example")
    mid = _new_meeting(c, "Brainstorm")
    c.post(f"/api/meetings/{mid}/transcript", json={"text": "Sara: What if we ran a referral campaign?\nOmar: How about a podcast?"})
    run_id = c.post(f"/api/meetings/{mid}/process?sync=true").json()["run_id"]
    run = c.get(f"/api/workflow-runs/{run_id}").json()
    assert run["status"] == "completed_no_plan" and run["stages"]["human_approval"]["status"] == "skipped"
    d = c.get(f"/api/meetings/{mid}").json()
    assert d["meeting"]["status"] == "analysis_completed" and not d["projects"]
    assert any(i["category"] == "idea" for i in d["items"])
