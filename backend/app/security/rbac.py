"""Deterministic role-based access control. The LLM never participates in these decisions."""
from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    "org.manage": "Manage organization settings",
    "users.manage": "Manage users and roles",
    "policies.manage": "Configure AI and automation policies",
    "integrations.manage": "Configure integrations",
    "audit.read": "Read audit logs",
    "security.read": "Read security events",
    "llm.manage": "Configure LLM settings",
    "observability.read": "View observability metrics",
    "meetings.read": "View authorized meetings",
    "meetings.create": "Create meetings",
    "meetings.upload": "Upload recordings and documents",
    "meetings.review": "Review and edit extracted outcomes",
    "knowledge.read": "Search organizational knowledge",
    "knowledge.upload": "Add documents to the knowledge base",
    "projects.read": "View projects",
    "projects.propose": "Generate and submit project proposals",
    "projects.approve": "Approve project proposals",
    "projects.manage": "Edit projects and milestones",
    "tasks.read": "View tasks",
    "tasks.update_own": "Update progress on own tasks",
    "tasks.update": "Update tasks in scope",
    "tasks.approve": "Approve task publication and deadline changes",
    "tasks.assign": "Approve assignments",
    "approvals.read": "View approval requests",
    "approvals.decide": "Approve or reject requests in scope",
    "team.read": "View authorized employee directory",
    "reports.read": "View progress reports",
    "reports.org": "View organization-wide executive reports",
    "tools.hr.read": "Use HR read tools",
    "tools.jira.read": "Use Jira read tools",
    "tools.jira.write": "Use Jira write tools (with approval)",
    "tools.slack.read": "Read authorized Slack messages",
    "tools.slack.send": "Send Slack messages (with approval or policy)",
}

_READ_BASE = {"meetings.read", "knowledge.read", "projects.read", "tasks.read", "team.read"}

ROLES: dict[str, dict] = {
    "org_admin": {
        "name": "Organization Administrator", "scope": "organization",
        "permissions": _READ_BASE | {
            "org.manage", "users.manage", "policies.manage", "integrations.manage", "audit.read",
            "security.read", "llm.manage", "observability.read", "meetings.create", "knowledge.upload",
            "approvals.read", "reports.read", "tools.hr.read", "tools.jira.read", "tools.slack.read",
        },
    },
    "executive": {
        "name": "Executive Board Member", "scope": "organization",
        "permissions": _READ_BASE | {
            "projects.approve", "tasks.approve", "tasks.assign", "approvals.read", "approvals.decide",
            "reports.read", "reports.org", "tools.jira.read", "tools.jira.write", "tools.slack.send",
            "tools.slack.read", "observability.read",
        },
    },
    "dept_manager": {
        "name": "Department Manager", "scope": "department",
        "permissions": _READ_BASE | {
            "meetings.create", "meetings.upload", "meetings.review", "knowledge.upload",
            "projects.propose", "projects.approve", "projects.manage", "tasks.update", "tasks.approve",
            "tasks.assign", "tasks.update_own", "approvals.read", "approvals.decide", "reports.read",
            "tools.hr.read", "tools.jira.read", "tools.jira.write", "tools.slack.send", "tools.slack.read",
        },
    },
    "organizer": {
        "name": "Meeting Organizer", "scope": "department",
        "permissions": _READ_BASE | {
            "meetings.create", "meetings.upload", "meetings.review", "knowledge.upload",
            "projects.propose", "approvals.read", "tasks.update_own", "tools.hr.read", "tools.jira.read",
            "tools.slack.read",
        },
    },
    "employee": {
        "name": "Employee", "scope": "self",
        "permissions": _READ_BASE | {"tasks.update_own"},
    },
    "viewer": {
        "name": "Viewer", "scope": "organization",
        "permissions": {"meetings.read", "projects.read", "tasks.read", "knowledge.read"},
    },
}

# Which permission an approval action requires; scope is checked separately.
ACTION_PERMISSIONS: dict[str, str] = {
    "approve_project": "projects.approve",
    "publish_tasks": "tasks.approve",
    "assign_task": "tasks.assign",
    "change_deadline": "tasks.approve",
    "jira.create_issue": "tools.jira.write",
    "jira.update_issue": "tools.jira.write",
    "slack.send_message": "tools.slack.send",
    "share_meeting_summary": "tools.slack.send",
    "delete_record": "projects.manage",
    "modify_scope": "projects.approve",
}


def role_scope(role_key: str) -> str:
    return ROLES.get(role_key, {}).get("scope", "self")


def has_permission(perms: set[str], perm: str) -> bool:
    return perm in perms


def can_decide_approval(ctx, approval) -> tuple[bool, str]:
    """Deterministic approval authority check: org, permission, department scope, no self-approval
    of own consequential request unless the approver also holds the permission at org scope."""
    if approval.org_id != ctx.org_id:
        return False, "cross_organization"
    if "approvals.decide" not in ctx.permissions:
        return False, "missing approvals.decide"
    needed = approval.required_permission
    if needed not in ctx.permissions:
        return False, f"missing {needed}"
    scope = role_scope(ctx.role_key)
    if scope == "department" and approval.department_id is not None and approval.department_id != ctx.department_id:
        return False, "outside department scope"
    if scope == "self":
        return False, "role cannot approve"
    return True, "ok"


def can_view_meeting(ctx, meeting, participant_user_ids: set[int]) -> bool:
    """Confidentiality rules. Admins get NO automatic access to restricted/department content."""
    if meeting.org_id != ctx.org_id or "meetings.read" not in ctx.permissions:
        return False
    if meeting.organizer_user_id == ctx.user_id or ctx.user_id in participant_user_ids:
        return True
    if meeting.confidentiality == "organization":
        return True
    if meeting.confidentiality == "department":
        if ctx.role_key == "executive":
            return True
        return meeting.department_id is not None and meeting.department_id == ctx.department_id
    return False  # restricted: participants/organizer only
