"""HR / Jira / Slack adapters. DEMO adapters persist simulated records locally (always flagged
simulated). CONNECTED adapters call real APIs with credentials from environment variables only;
they are UNVERIFIED in this repository until tested with real credentials."""
from __future__ import annotations

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Department, EmployeeProfile, SimJiraIssue, SimSlackMessage, Task


class ToolUnavailable(Exception):
    pass


def _emp_dict(e: EmployeeProfile) -> dict:
    # work-relevant fields only: no payroll, medical, disciplinary or personal attributes
    return {"id": e.id, "full_name": e.full_name, "job_title": e.job_title, "department_id": e.department_id,
            "skills": e.skills, "responsibilities": e.responsibilities, "is_manager": e.is_manager,
            "capacity_hours_per_week": e.capacity_hours_per_week, "slack_handle": e.slack_handle,
            "is_active": e.is_active}


# ------------------------------------------------------------------ HR
class DemoHR:
    simulated = True

    def __init__(self, db: Session, org_id: int):
        self.db, self.org_id = db, org_id

    def list_employees(self, department_id=None):
        q = select(EmployeeProfile).where(EmployeeProfile.org_id == self.org_id, EmployeeProfile.is_active.is_(True))
        if department_id:
            q = q.where(EmployeeProfile.department_id == department_id)
        return [_emp_dict(e) for e in self.db.scalars(q.order_by(EmployeeProfile.id)).all()]

    def get_departments(self):
        return [{"id": d.id, "name": d.name, "name_ar": d.name_ar, "keywords": d.keywords,
                 "manager_employee_id": d.manager_employee_id}
                for d in self.db.scalars(select(Department).where(Department.org_id == self.org_id)).all()]

    def get_workload(self, employee_ids=None):
        q = select(Task.assignee_id, func.coalesce(func.sum(Task.estimated_effort_hours), 0)).where(
            Task.org_id == self.org_id, Task.assignee_id.is_not(None),
            Task.execution_status.notin_(["completed", "cancelled"])).group_by(Task.assignee_id)
        load = {int(a): float(h) for a, h in self.db.execute(q).all()}
        ids = employee_ids or [e["id"] for e in self.list_employees()]
        return {str(i): load.get(i, 0.0) for i in ids}


class ConnectedHR:
    """Generic HR REST adapter (GET {HR_API_BASE_URL}/employees, /departments). UNVERIFIED."""
    simulated = False

    def __init__(self, db: Session, org_id: int):
        st = get_settings()
        if not st.hr_api_base_url or not st.hr_api_token:
            raise ToolUnavailable("HR connected mode not configured")
        self.base, self.headers = st.hr_api_base_url.rstrip("/"), {"Authorization": f"Bearer {st.hr_api_token}"}
        self.timeout = st.tool_timeout_seconds

    def _get(self, path, params=None):
        r = httpx.get(f"{self.base}{path}", headers=self.headers, params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def list_employees(self, department_id=None):
        allowed = {"id", "full_name", "job_title", "department_id", "skills", "responsibilities",
                   "capacity_hours_per_week", "is_active", "is_manager", "slack_handle"}
        return [{k: v for k, v in e.items() if k in allowed}
                for e in self._get("/employees", {"department_id": department_id} if department_id else None)]

    def get_departments(self):
        return self._get("/departments")

    def get_workload(self, employee_ids=None):
        return {}  # unknown unless the provider exposes it — never invented


# ------------------------------------------------------------------ Jira
class DemoJira:
    simulated = True

    def __init__(self, db: Session, org_id: int):
        self.db, self.org_id = db, org_id

    def _issue(self, i: SimJiraIssue) -> dict:
        return {"key": i.key, "summary": i.summary, "status": i.status, "assignee": i.assignee,
                "due_date": i.due_date.isoformat() if i.due_date else None, "labels": i.labels,
                "url": f"demo://jira/{i.key}", "simulated": True}

    def search_issues(self, query, max_results=10):
        words = [w for w in query.split() if len(w) > 2][:6] or [query]
        conds = [SimJiraIssue.summary.ilike(f"%{w}%") for w in words] + [SimJiraIssue.description.ilike(f"%{w}%") for w in words]
        rows = self.db.scalars(select(SimJiraIssue).where(SimJiraIssue.org_id == self.org_id, or_(*conds))
                               .limit(max_results)).all()
        return [self._issue(i) for i in rows]

    def get_issue(self, key):
        i = self.db.scalar(select(SimJiraIssue).where(SimJiraIssue.org_id == self.org_id, SimJiraIssue.key == key))
        if not i:
            raise LookupError(f"issue {key} not found")
        return self._issue(i)

    def create_issue(self, project_key, summary, description="", assignee_employee_id=None, due_date=None, labels=None,
                     local_task_id=None):
        n = (self.db.scalar(select(func.count()).select_from(SimJiraIssue).where(
            SimJiraIssue.org_id == self.org_id, SimJiraIssue.project_key == project_key)) or 0) + 1
        key = f"{project_key}-{n}"
        while self.db.scalar(select(SimJiraIssue.id).where(SimJiraIssue.org_id == self.org_id, SimJiraIssue.key == key)):
            n += 1
            key = f"{project_key}-{n}"
        assignee = ""
        if assignee_employee_id:
            e = self.db.get(EmployeeProfile, assignee_employee_id)
            assignee = e.full_name if e and e.org_id == self.org_id else ""
        i = SimJiraIssue(org_id=self.org_id, key=key, project_key=project_key, summary=summary, description=description,
                         assignee=assignee, due_date=due_date, labels=list(labels or []) + ["m2e-agent"], origin="app")
        self.db.add(i)
        self.db.flush()
        return {"key": key, "url": f"demo://jira/{key}", "simulated": True}

    def update_issue(self, key, status=None, due_date=None, assignee_employee_id=None):
        i = self.db.scalar(select(SimJiraIssue).where(SimJiraIssue.org_id == self.org_id, SimJiraIssue.key == key))
        if not i:
            raise LookupError(f"issue {key} not found")
        changed = []
        if status:
            i.status = status
            changed.append("status")
        if due_date:
            i.due_date = due_date
            changed.append("due_date")
        if assignee_employee_id:
            e = self.db.get(EmployeeProfile, assignee_employee_id)
            if e and e.org_id == self.org_id:
                i.assignee = e.full_name
                changed.append("assignee")
        return {"key": key, "updated_fields": changed, "simulated": True}


class ConnectedJira:
    """Jira Cloud REST v3 (basic auth email + API token from env). UNVERIFIED without real credentials."""
    simulated = False

    def __init__(self, db: Session, org_id: int):
        st = get_settings()
        if not (st.jira_base_url and st.jira_email and st.jira_api_token):
            raise ToolUnavailable("Jira connected mode not configured")
        if not st.jira_base_url.startswith("https://"):
            raise ToolUnavailable("Jira base URL must be https")
        self.base, self.auth, self.timeout = st.jira_base_url.rstrip("/"), (st.jira_email, st.jira_api_token), st.tool_timeout_seconds
        self.db, self.org_id = db, org_id

    def _req(self, method, path, **kw):
        r = httpx.request(method, f"{self.base}/rest/api/3{path}", auth=self.auth, timeout=self.timeout, **kw)
        r.raise_for_status()
        return r.json() if r.content else {}

    def search_issues(self, query, max_results=10):
        safe = query.replace('"', " ")
        data = self._req("GET", "/search", params={"jql": f'text ~ "{safe}"', "maxResults": max_results})
        return [{"key": i["key"], "summary": i["fields"]["summary"], "status": i["fields"]["status"]["name"],
                 "simulated": False} for i in data.get("issues", [])]

    def get_issue(self, key):
        i = self._req("GET", f"/issue/{key}")
        return {"key": i["key"], "summary": i["fields"]["summary"], "status": i["fields"]["status"]["name"], "simulated": False}

    def create_issue(self, project_key, summary, description="", assignee_employee_id=None, due_date=None, labels=None,
                     local_task_id=None):
        fields = {"project": {"key": project_key}, "summary": summary, "issuetype": {"name": "Task"},
                  "labels": list(labels or []) + ["m2e-agent"],
                  "description": {"type": "doc", "version": 1, "content": [
                      {"type": "paragraph", "content": [{"type": "text", "text": description[:30000] or summary}]}]}}
        if due_date:
            fields["duedate"] = due_date.isoformat()
        i = self._req("POST", "/issue", json={"fields": fields})
        return {"key": i["key"], "url": f"{self.base}/browse/{i['key']}", "simulated": False}

    def update_issue(self, key, status=None, due_date=None, assignee_employee_id=None):
        fields = {}
        if due_date:
            fields["duedate"] = due_date.isoformat()
        if fields:
            self._req("PUT", f"/issue/{key}", json={"fields": fields})
        return {"key": key, "updated_fields": list(fields), "simulated": False}


# ------------------------------------------------------------------ Slack
class DemoSlack:
    simulated = True

    def __init__(self, db: Session, org_id: int):
        self.db, self.org_id = db, org_id

    def search_messages(self, query, channel=None):
        words = [w for w in query.split() if len(w) > 2][:6] or [query]
        q = select(SimSlackMessage).where(SimSlackMessage.org_id == self.org_id,
                                          or_(*[SimSlackMessage.text.ilike(f"%{w}%") for w in words]))
        if channel:
            q = q.where(SimSlackMessage.channel == channel)
        return [{"channel": m.channel, "author": m.author, "text": m.text, "ts": m.created_at.isoformat(), "simulated": True}
                for m in self.db.scalars(q.order_by(SimSlackMessage.id.desc()).limit(20)).all()]

    def send_message(self, channel=None, recipient_employee_id=None, text="", kind="message", dedupe_key=None):
        recipient = ""
        if recipient_employee_id:
            e = self.db.get(EmployeeProfile, recipient_employee_id)
            recipient = f"@{e.slack_handle or e.full_name}" if e else ""
        m = SimSlackMessage(org_id=self.org_id, channel=channel or "direct-message", recipient=recipient, text=text,
                            kind=kind, origin="app")
        self.db.add(m)
        self.db.flush()
        return {"message_id": f"sim-{m.id}", "channel": m.channel, "recipient": recipient, "simulated": True}


class ConnectedSlack:
    """Slack Web API chat.postMessage with a bot token from env. UNVERIFIED without real credentials."""
    simulated = False

    def __init__(self, db: Session, org_id: int):
        st = get_settings()
        if not st.slack_bot_token:
            raise ToolUnavailable("Slack connected mode not configured")
        self.headers, self.timeout = {"Authorization": f"Bearer {st.slack_bot_token}"}, st.tool_timeout_seconds
        self.db = db

    def search_messages(self, query, channel=None):
        raise ToolUnavailable("search requires a user token; disabled in connected mode")

    def send_message(self, channel=None, recipient_employee_id=None, text="", kind="message", dedupe_key=None):
        target = channel
        if recipient_employee_id:
            e = self.db.get(EmployeeProfile, recipient_employee_id)
            target = e.slack_handle if e and e.slack_handle else None
        if not target:
            raise ToolUnavailable("no Slack destination")
        r = httpx.post("https://slack.com/api/chat.postMessage", headers=self.headers, timeout=self.timeout,
                       json={"channel": target.lstrip("#"), "text": text})
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"slack error: {data.get('error')}")
        return {"message_id": data.get("ts"), "channel": target, "simulated": False}


ADAPTERS = {"hr": (DemoHR, ConnectedHR), "jira": (DemoJira, ConnectedJira), "slack": (DemoSlack, ConnectedSlack)}


def get_adapter(db: Session, org_id: int, provider: str, mode: str):
    demo, connected = ADAPTERS[provider]
    return connected(db, org_id) if mode == "connected" else demo(db, org_id)

