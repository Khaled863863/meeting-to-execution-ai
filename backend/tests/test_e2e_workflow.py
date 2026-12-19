"""End-to-end API test of the hackathon demo scenario (spec §23, steps 1–15)."""
from tests.conftest import create_processed_meeting


def _ops_dept(c):
    return next(d["id"] for d in c.get("/api/departments").json() if d["name"] == "Operations")


def test_full_meeting_to_execution_workflow(client_for):
    organizer = client_for("organizer@nahda.example")
    mid = create_processed_meeting(organizer, department_id=_ops_dept(organizer))

    detail = organizer.get(f"/api/meetings/{mid}").json()
    run = detail["run"]
    assert run["status"] == "awaiting_approval", run
    assert all(run["stages"][s]["status"] == "completed" for s in list(run["stages"])[:11])
    # 2–3: analysis with separated ideas and decisions, each with source references
    items = detail["items"]
    cats = {i["category"] for i in items}
    assert {"decision", "idea", "commitment", "action_item", "risk", "question", "topic"} <= cats
    decisions = [i for i in items if i["category"] == "decision"]
    ideas = [i for i in items if i["category"] == "idea"]
    assert all(i["statement_type"] == "decided" for i in decisions)
    assert all(i["statement_type"] == "suggested" for i in ideas)
    assert all(i["source_refs"] and i["source_refs"][0]["quote"] for i in items)
    assert detail["analysis"]["analyzer"] == "rule_based" and detail["analysis"]["is_ai_inference"] is False
    # 4–5: historical knowledge retrieved, existing related project discovered
    titles = " ".join(k["title"] for k in detail["analysis"]["related_knowledge"])
    assert "October" in titles or "Help Center" in titles
    proj = detail["projects"][0]
    assert "Knowledge Center" in proj["title"]
    related = {r["key"] for r in proj["related_projects"]}
    assert "HCR" in related, proj["related_projects"]
    # 6–8: evidence-backed project, tasks, owner recommendations with explanations
    assert proj["source_refs"] and proj["objectives"]
    tasks = [t for t in detail["tasks"] if t["parent_task_id"] is None]
    assert len(tasks) >= 6
    assert any(t["recommended_assignee"] == "Sara Haddad" for t in tasks)
    assert all(t["assignment_explanation"] for t in tasks)
    assert any(not t["dates_confirmed"] for t in tasks)  # unknown dates are labelled proposed
    # 9: duplicate / conflict detection
    dup = run["context"]["duplicates"]
    assert dup["recommendation"] in ("link_to_existing", "create_new_and_link")
    assert dup["conflicts"], "conflict with the October 'on hold' decision expected"

    # 10: manager approves (department manager of Operations)
    mgr = client_for("layla@nahda.example")
    approvals = [a for a in mgr.get("/api/approvals?status=pending").json() if a["target_id"] == proj["id"]]
    by_type = {a["action_type"]: a for a in approvals}
    assert set(by_type) == {"approve_project", "publish_tasks"}
    assert by_type["publish_tasks"]["can_decide"]
    r = mgr.post(f"/api/approvals/{by_type['approve_project']['id']}/decide", json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "executed", r.text
    r = mgr.post(f"/api/approvals/{by_type['publish_tasks']['id']}/decide",
                 json={"decision": "approve", "payload_hash": by_type["publish_tasks"]["payload_hash"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "executed", r.json()
    assert r.json()["execution_result"]["simulated"] is True

    # 11–12: Jira (simulated) issues + Slack (simulated) notifications exist
    issues = mgr.get("/api/integrations/jira/issues").json()
    published = [i for i in issues if i["origin"] == "app"]
    assert len(published) == len(tasks)
    assert all(i["simulated"] for i in published)
    msgs = mgr.get("/api/integrations/slack/messages").json()
    assert any(m["kind"] == "assignment" for m in msgs)
    # idempotent retry: no duplicates
    r = mgr.post(f"/api/approvals/{by_type['publish_tasks']['id']}/execute")
    assert r.status_code == 409  # already executed

    # 13: progress reflected (employee updates own task → status sync to simulated Jira)
    pd = mgr.get(f"/api/projects/{proj['id']}").json()
    assert pd["project"]["status"] == "active"
    sara_task = next(t for t in pd["tasks"] if t["assignee"] == "Sara Haddad" and t["parent_task_id"] is None)
    sara = client_for("sara@nahda.example")
    r = sara.patch(f"/api/tasks/{sara_task['id']}/progress", json={"progress": 40})
    assert r.status_code == 200, r.text
    assert r.json()["execution_status"] == "in_progress" and r.json()["jira_sync"]["synced"] is True
    # 14: routine follow-up generated
    assert pd["followups"] and pd["reports"]
    stats = mgr.post("/api/followup/run").json()
    assert isinstance(stats["reminder"], int)
    # 15: audit trail shows the workflow
    admin = client_for("admin@nahda.example")
    actions = {a["action"] for a in admin.get("/api/admin/audit?limit=500").json()}
    for needed in ("meeting.created", "workflow.started", "workflow.approval_requested", "approval.approved",
                   "tool.jira.create_issue", "tool.slack.send_message", "approval.executed", "task.progress_updated"):
        assert needed in actions, needed
