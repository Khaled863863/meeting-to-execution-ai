"""Projects and tasks generated from a meeting inherit that meeting's confidentiality.

Regression test: before the fix, a project generated from a *restricted* meeting (and its decisions and tasks) was
listed to every user in the organization, although the meeting itself returned 404 to them.
"""

RESTRICTED_MEETING = 4  # "Confidential Organizational Planning" (seed); participants: board@, layla@
NOTES = """Layla Mansour (Operations): We decided to close the Zahle branch office in March and merge it into Beirut.
Layla Mansour (Operations): I will prepare the staff relocation plan for the Zahle closure by next Friday."""
OUTSIDERS = ["sara@nahda.example", "viewer@nahda.example", "admin@nahda.example", "organizer@nahda.example",
             "yousef@nahda.example"]


def _restricted_project(client_for):
    layla = client_for("layla@nahda.example")
    assert layla.get(f"/api/meetings/{RESTRICTED_MEETING}").status_code == 200
    assert layla.post(f"/api/meetings/{RESTRICTED_MEETING}/transcript", json={"text": NOTES}).status_code == 200
    assert layla.post(f"/api/meetings/{RESTRICTED_MEETING}/process?sync=true").status_code == 200
    projects = [p for p in layla.get("/api/projects").json() if p.get("source_meeting_id") == RESTRICTED_MEETING]
    assert projects, "participant must see the project generated from the restricted meeting"
    return layla, projects[0]


def test_restricted_meeting_project_hidden_from_non_participants(client_for):
    layla, proj = _restricted_project(client_for)
    task_ids = [t["id"] for t in layla.get(f"/api/projects/{proj['id']}").json()["tasks"]]
    assert task_ids
    for email in OUTSIDERS:
        c = client_for(email)
        assert c.get(f"/api/meetings/{RESTRICTED_MEETING}").status_code == 404
        assert "Zahle" not in c.get("/api/projects").text, email
        assert c.get(f"/api/projects/{proj['id']}").status_code == 404, email
        tasks = c.get("/api/tasks")
        assert tasks.status_code != 200 or "Zahle" not in tasks.text, email
        dash = c.get("/api/dashboard")
        assert dash.status_code != 200 or "Zahle" not in dash.text, email
        appr = c.get("/api/approvals")
        assert appr.status_code != 200 or "Zahle" not in appr.text, email
        team = c.get("/api/team")
        assert team.status_code != 200 or "Zahle" not in team.text, email
        for tid in task_ids:
            assert c.patch(f"/api/tasks/{tid}", json={"title": "renamed by outsider"}).status_code in (403, 404), email


def test_restricted_meeting_project_visible_to_participants(client_for):
    _, proj = _restricted_project(client_for)
    board = client_for("board@nahda.example")
    assert any(p["id"] == proj["id"] for p in board.get("/api/projects").json())
    assert board.get(f"/api/projects/{proj['id']}").status_code == 200
