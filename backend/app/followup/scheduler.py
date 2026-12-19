"""Background follow-up processing: approval expiry, status sync, deadline reminders, overdue and blocker
escalation, dependency monitoring, weekly reports. It only notifies and reports — it NEVER creates new
commitments or tasks. Duplicate notifications are prevented by unique dedupe keys."""
from __future__ import annotations

import hashlib
import logging
import threading
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.integrations import gateway
from app.models import (
    Approval, AutomationPolicy, Department, ExternalMapping, FollowUpSchedule, Membership, Notification,
    NotificationPreference, Organization, Project, Task, TaskDependency, utcnow,
)
from app.observability.audit import record_audit
from app.observability.telemetry import record_event
from app.reports import project_report

log = logging.getLogger("m2e.scheduler")
JIRA_TO_LOCAL = {"To Do": "not_started", "In Progress": "in_progress", "Blocked": "blocked", "Done": "completed"}


def _policy(db: Session, org_id: int, key: str) -> AutomationPolicy | None:
    p = db.scalar(select(AutomationPolicy).where(AutomationPolicy.org_id == org_id, AutomationPolicy.key == key))
    return p if p and p.enabled else None


def _user_of(db: Session, org_id: int, employee_id: int | None) -> int | None:
    if not employee_id:
        return None
    return db.scalar(select(Membership.user_id).where(Membership.org_id == org_id, Membership.employee_id == employee_id))


def _notify(db: Session, org_id: int, employee_id: int | None, kind: str, title: str, body: str, link: str,
            dedupe_key: str, stats: dict) -> bool:
    if db.scalar(select(Notification.id).where(Notification.dedupe_key == dedupe_key)):
        stats["deduplicated"] += 1
        return False
    uid = _user_of(db, org_id, employee_id)
    if uid:
        pref = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == uid,
                                                               NotificationPreference.org_id == org_id))
        if pref and pref.muted and kind == "reminder":
            stats["muted"] += 1
            return False
    db.add(Notification(org_id=org_id, user_id=uid, employee_id=employee_id, kind=kind, title=title, body=body,
                        link=link, dedupe_key=dedupe_key))
    stats[kind] = stats.get(kind, 0) + 1
    return True


def _slack(db: Session, org_id: int, policy_key: str, args: dict, stats: dict) -> None:
    try:
        gateway.invoke(db, gateway.system_actor(org_id), "slack.send_message", args, policy_key=policy_key)
        stats["slack_sent"] += 1
    except (gateway.ToolDenied, gateway.ToolFailed) as e:
        stats["slack_blocked"] += 1
        log.info("slack follow-up not sent: %s", getattr(e, "reason", e))


def _freq_bucket(db: Session, org_id: int, employee_id: int | None, default: int) -> int:
    uid = _user_of(db, org_id, employee_id)
    freq = default
    if uid:
        pref = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == uid,
                                                               NotificationPreference.org_id == org_id))
        if pref:
            freq = max(1, pref.reminder_frequency_days)
    return date.today().toordinal() // freq


def process_org(db: Session, org_id: int, today: date | None = None) -> dict:
    today = today or date.today()
    now = utcnow()
    stats = {"expired_approvals": 0, "synced": 0, "reminder": 0, "overdue": 0, "escalation": 0, "blocker": 0,
             "dependency": 0, "reports": 0, "deduplicated": 0, "muted": 0, "slack_sent": 0, "slack_blocked": 0}
    # 1. approval expiry
    for a in db.scalars(select(Approval).where(Approval.org_id == org_id, Approval.status == "pending",
                                               Approval.expires_at < now)).all():
        a.status = "expired"
        stats["expired_approvals"] += 1
    # 2. status synchronization from Jira (read) — authorized by policy
    if _policy(db, org_id, "auto_sync_status"):
        for mp in db.scalars(select(ExternalMapping).where(ExternalMapping.org_id == org_id, ExternalMapping.provider == "jira",
                                                           ExternalMapping.local_type == "task")).all():
            try:
                issue = gateway.invoke(db, gateway.system_actor(org_id), "jira.get_issue", {"key": mp.external_id}).data
            except (gateway.ToolDenied, gateway.ToolFailed):
                continue
            t = db.get(Task, mp.local_id)
            new = JIRA_TO_LOCAL.get(issue.get("status"))
            if t and new and t.execution_status != new and t.updated_at < now - timedelta(seconds=5):
                t.execution_status = new
                if new == "completed":
                    t.progress = 100
                stats["synced"] += 1
    rem = _policy(db, org_id, "auto_internal_reminders")
    esc = _policy(db, org_id, "escalate_overdue")
    days_before = (rem.config or {}).get("days_before_due", 3) if rem else 3
    esc_days = (esc.config or {}).get("after_days_overdue", 2) if esc else None
    depts = {d.id: d for d in db.scalars(select(Department).where(Department.org_id == org_id)).all()}
    tasks = db.scalars(select(Task).where(Task.org_id == org_id, Task.approval_status == "approved",
                                          Task.parent_task_id.is_(None),
                                          Task.execution_status.notin_(["completed", "cancelled"]))).all()
    for t in tasks:
        link = f"/projects/{t.project_id}"
        if t.due_date and today <= t.due_date <= today + timedelta(days=days_before) and rem:
            bucket = _freq_bucket(db, org_id, t.assignee_id, (rem.config or {}).get("frequency_days", 2))
            key = f"reminder:{t.id}:{t.due_date}:{bucket}"
            if _notify(db, org_id, t.assignee_id, "reminder", f"Reminder: {t.key} is due {t.due_date}",
                       f"{t.title} — progress {t.progress}%.", link, key, stats) and t.assignee_id:
                _slack(db, org_id, "auto_internal_reminders", {"recipient_employee_id": t.assignee_id, "kind": "reminder",
                       "dedupe_key": key, "text": f"Reminder: {t.key} \"{t.title}\" is due on {t.due_date}. Current progress {t.progress}%."}, stats)
        if t.due_date and t.due_date < today:
            days_late = (today - t.due_date).days
            _notify(db, org_id, t.assignee_id, "overdue", f"Overdue: {t.key} ({days_late} day(s))", t.title, link,
                    f"overdue:{t.id}:{t.due_date}", stats)
            if esc_days is not None and days_late >= esc_days:
                mgr = depts.get(t.department_id).manager_employee_id if t.department_id in depts else None
                if mgr:
                    key = f"escalation:{t.id}:{t.due_date}"
                    if _notify(db, org_id, mgr, "escalation", f"Escalation: {t.key} is {days_late} day(s) overdue",
                               f"{t.title}. No new commitments were created; please review with the assignee.", link, key, stats):
                        _slack(db, org_id, "escalate_overdue", {"recipient_employee_id": mgr, "kind": "escalation",
                               "dedupe_key": key, "text": f"Escalation: task {t.key} \"{t.title}\" is {days_late} day(s) overdue."}, stats)
        if t.execution_status == "blocked":
            mgr = depts.get(t.department_id).manager_employee_id if t.department_id in depts else None
            h = hashlib.sha256((t.blocker_note or "").encode()).hexdigest()[:8]
            _notify(db, org_id, mgr, "blocker", f"Blocker reported on {t.key}", t.blocker_note or t.title, link,
                    f"blocker:{t.id}:{h}", stats)
        for dep in db.scalars(select(TaskDependency).where(TaskDependency.task_id == t.id)).all():
            pre = db.get(Task, dep.depends_on_task_id)
            if pre and (pre.execution_status == "blocked" or (pre.due_date and pre.due_date < today and pre.execution_status != "completed")):
                _notify(db, org_id, t.assignee_id, "dependency", f"Dependency at risk for {t.key}",
                        f"{t.key} depends on {pre.key} which is {'blocked' if pre.execution_status == 'blocked' else 'overdue'}.",
                        link, f"dependency:{t.id}:{pre.id}:{pre.execution_status}:{today.isocalendar()[1]}", stats)
    # 3. scheduled follow-ups (weekly reports / check-ins)
    rep_pol = _policy(db, org_id, "auto_reports")
    for fs in db.scalars(select(FollowUpSchedule).where(FollowUpSchedule.org_id == org_id, FollowUpSchedule.enabled.is_(True),
                                                        FollowUpSchedule.next_run_at <= now)).all():
        if fs.kind in ("weekly_report", "project_checkin") and fs.project_id and rep_pol:
            proj = db.get(Project, fs.project_id)
            rep = project_report(db, proj, kind="weekly" if fs.kind == "weekly_report" else "checkin")
            stats["reports"] += 1
            _slack(db, org_id, "auto_reports", {"channel": "#projects", "kind": "report",
                   "dedupe_key": f"report:{rep.id}", "text": rep.body[:2900]}, stats)
        fs.last_run_at, fs.next_run_at = now, now + timedelta(days=fs.frequency_days)
    db.commit()
    record_audit(db, org_id, None, "followup.run", "scheduler", "", details=stats, actor_label="system:scheduler")
    record_event("stage", "followup_run", org_id=org_id, data=stats)
    return stats


def run_all(today: date | None = None) -> dict:
    out = {}
    with SessionLocal() as db:
        for org in db.scalars(select(Organization)).all():
            out[org.slug] = process_org(db, org.id, today)
    return out


_stop = threading.Event()


def start_background_loop() -> threading.Thread | None:
    st = get_settings()
    if not st.scheduler_enabled:
        return None

    def loop():
        while not _stop.wait(st.scheduler_interval_seconds):
            try:
                run_all()
            except Exception:  # keep the scheduler alive; errors are logged
                log.exception("scheduler iteration failed")
    th = threading.Thread(target=loop, daemon=True, name="followup-scheduler")
    th.start()
    return th


def stop_background_loop() -> None:
    _stop.set()


