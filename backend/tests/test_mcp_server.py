"""The MCP facade must enforce exactly the same gateway rules as the HTTP API."""
import pytest

from app.integrations import mcp_server


def test_identity_resolved_server_side(fresh_db):
    a = mcp_server.resolve_actor("layla@nahda.example")
    assert a.origin == "mcp" and a.role_key == "dept_manager"
    with pytest.raises(PermissionError):
        mcp_server.resolve_actor("nobody@example.com")


def test_read_tool_allowed_and_payroll_blocked(fresh_db):
    a = mcp_server.resolve_actor("layla@nahda.example")
    ok = mcp_server.call_tool(a, "hr.get_departments", {})
    assert ok["ok"] and ok["simulated"]
    denied = mcp_server.call_tool(a, "hr.get_payroll", {})
    assert denied["ok"] is False and denied.get("denied")


def test_write_requires_approval(fresh_db):
    a = mcp_server.resolve_actor("layla@nahda.example")
    r = mcp_server.call_tool(a, "slack.send_message", {"channel": "#ops", "text": "hello"})
    assert r["ok"] is False and r.get("denied")
    r = mcp_server.call_tool(a, "jira.create_issue", {"project_key": "OPS", "summary": "x y z", "local_task_id": 1})
    assert r["ok"] is False and r.get("denied")


def test_tool_listing_and_knowledge(fresh_db):
    sara = mcp_server.resolve_actor("sara@nahda.example")
    tools = {t["name"]: t for t in mcp_server.list_tools_for(sara)}
    assert "jira.create_issue" in tools and "input_schema" in tools["jira.create_issue"]
    hits = mcp_server.search_knowledge(sara, "customer experience", k=3)
    assert all(not h["flagged_injection"] for h in hits)


def test_server_builds():
    srv = mcp_server.build_server(mcp_server.gateway.Actor(1, 1, "employee", set(), origin="mcp"))
    assert srv is not None
