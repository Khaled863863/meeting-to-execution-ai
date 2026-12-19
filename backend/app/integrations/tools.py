"""Tool registry: the ONLY tools the agent/application may call (allowlist). Each tool declares its
purpose, input/output schema, permission, read/write class, approval requirement and timeout."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown arguments are rejected


class HRListEmployees(_In):
    department_id: int | None = None


class HRGetDepartments(_In):
    pass


class HRGetWorkload(_In):
    employee_ids: list[int] | None = Field(default=None, max_length=200)


class JiraSearch(_In):
    query: str = Field(min_length=1, max_length=300)
    max_results: int = Field(default=10, ge=1, le=50)


class JiraGetIssue(_In):
    key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}-\d{1,7}$")


class JiraCreateIssue(_In):
    project_key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    summary: str = Field(min_length=3, max_length=255)
    description: str = Field(default="", max_length=8000)
    assignee_employee_id: int | None = None
    due_date: date | None = None
    labels: list[str] = Field(default_factory=list, max_length=10)
    local_task_id: int


class JiraUpdateIssue(_In):
    key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}-\d{1,7}$")
    status: str | None = Field(default=None, pattern=r"^(To Do|In Progress|Blocked|Done)$")
    due_date: date | None = None
    assignee_employee_id: int | None = None


class SlackSearch(_In):
    query: str = Field(min_length=1, max_length=300)
    channel: str | None = Field(default=None, pattern=r"^#[a-z0-9_-]{1,80}$")


class SlackSend(_In):
    # Recipients are structured ids validated against the org directory / channel allowlist.
    # Free-text addresses (emails, URLs) are impossible by schema.
    channel: str | None = Field(default=None, pattern=r"^#[a-z0-9_-]{1,80}$")
    recipient_employee_id: int | None = None
    text: str = Field(min_length=1, max_length=3000)
    kind: str = Field(default="message", pattern=r"^(message|assignment|reminder|escalation|summary|report)$")
    dedupe_key: str | None = Field(default=None, max_length=200)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    provider: str
    purpose: str
    input_model: type[BaseModel]
    access: str  # read | write
    permission: str
    requires_approval: bool
    timeout_s: float = 10.0
    output_schema: str = ""


REGISTRY: dict[str, ToolSpec] = {t.name: t for t in [
    ToolSpec("hr.list_employees", "hr", "List authorized employees (work fields only)", HRListEmployees, "read",
             "tools.hr.read", False, output_schema="[{id, full_name, job_title, department_id, skills, responsibilities, capacity_hours_per_week}]"),
    ToolSpec("hr.get_departments", "hr", "Retrieve departments", HRGetDepartments, "read", "tools.hr.read", False,
             output_schema="[{id, name, name_ar, keywords}]"),
    ToolSpec("hr.get_workload", "hr", "Retrieve available workload information", HRGetWorkload, "read", "tools.hr.read",
             False, output_schema="{employee_id: open_estimated_hours}"),
    ToolSpec("jira.search_issues", "jira", "Search existing projects and issues", JiraSearch, "read", "tools.jira.read",
             False, output_schema="[{key, summary, status, assignee}]"),
    ToolSpec("jira.get_issue", "jira", "Retrieve issue status", JiraGetIssue, "read", "tools.jira.read", False,
             output_schema="{key, summary, status, assignee, due_date}"),
    ToolSpec("jira.create_issue", "jira", "Create an approved issue (idempotent per local task)", JiraCreateIssue, "write",
             "tools.jira.write", True, output_schema="{key, url, simulated}"),
    ToolSpec("jira.update_issue", "jira", "Update authorized issue fields", JiraUpdateIssue, "write", "tools.jira.write",
             True, output_schema="{key, updated_fields, simulated}"),
    ToolSpec("slack.search_messages", "slack", "Retrieve authorized relevant messages", SlackSearch, "read",
             "tools.slack.read", False, output_schema="[{channel, author, text, ts}]"),
    ToolSpec("slack.send_message", "slack", "Send approved notifications / policy-allowed reminders", SlackSend, "write",
             "tools.slack.send", True, output_schema="{message_id, channel, simulated}"),
]}

# Tools that exist in external systems but are deliberately NOT exposed (never allowlisted):
FORBIDDEN_EXAMPLES = ["hr.get_salaries", "hr.get_payroll", "hr.get_medical_records", "users.grant_admin",
                      "db.delete_all", "email.send_external"]
