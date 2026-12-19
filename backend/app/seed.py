"""Fictional demo data. All organizations, people, meetings and records are invented.

Usage: python -m app.seed [--reset]"""
from __future__ import annotations

import sys
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.analyzer import rule_based_analyze
from app.ai.llm import PROMPT_VERSION
from app.ai.schemas import CATEGORIES, CATEGORY_SINGULAR, DEFAULT_STATEMENT_TYPE
from app.config import get_settings
from app.db import Base, SessionLocal, engine
from app.ingestion import parse_transcript, sec_to_ts
from app.models import (
    AnalysisResult, AutomationPolicy, Department, EmployeeProfile, ExternalMapping, ExtractedItem, IntegrationConnection,
    Meeting, MeetingParticipant, Membership, Milestone, Organization, Permission, Project, Role, RolePermission,
    SimJiraIssue, SimSlackMessage, Task, TaskDependency, Transcript, TranscriptSegment, User,
)
from app.rag import store
from app.security.auth import hash_password
from app.security.rbac import PERMISSIONS, ROLES

TODAY = date.today()


def d(days: int) -> date:
    return TODAY + timedelta(days=days)


OCT_SYNC = """[00:00:05] Layla Mansour (Operations): Agenda item 1: Help center and self-service support
[00:00:20] Rana Saleh (Operations): Currently our average first response time is 20 hours and most tickets are basic how-to questions.
[00:01:00] Yousef Nasser (Technology): We evaluated three help center platforms, and the best option needs single sign-on with the customer portal.
[00:01:40] Yousef Nasser (Technology): The risk is that the customer portal SSO upgrade will not be ready before January.
[00:02:10] Layla Mansour (Operations): We decided to put the Help Center Revamp project on hold until the customer portal SSO upgrade is complete.
[00:02:45] Khaled Rahim (Finance): How about we evaluate a support chatbot as a cheaper first step?
[00:03:20] Layla Mansour (Operations): Let's revisit the help center in the next quarter planning meeting.
"""
SEP_BOARD = """[00:00:10] Hassan Farouk (Board): Agenda item 1: Customer loyalty program proposal
[00:00:40] Amal Youssef (Marketing): The proposal is a points-based loyalty program for repeat logistics customers, estimated at 400,000 for the first year.
[00:01:30] Khaled Rahim (Finance): The current budget cannot absorb this cost without cutting the warehouse automation program.
[00:02:10] Hassan Farouk (Board): The board decided to postpone the customer loyalty program to next year because of budget constraints.
[00:02:50] Amal Youssef (Marketing): I will prepare a smaller pilot proposal for review next year.
"""
TECH_REVIEW = """[00:00:05] Yousef Nasser (Technology): Agenda item 1: Customer portal architecture
[00:00:30] Hiba Darwish (Technology): We agreed to migrate the customer portal login to OpenID Connect as part of the SSO upgrade.
[00:01:10] Karim Aboud (Technology): I will prepare the security test plan for the new login flow.
"""
HR_RESTRICTED = """[00:00:05] Hassan Farouk (Board): Agenda item 1: Confidential organizational planning
[00:00:40] Layla Mansour (Operations): We discussed confidential team structure options; no decisions were made.
"""
ORBIT = """[00:00:05] Pia Lund (Strategy): Agenda item 1: Orbit confidential pricing plan
[00:00:30] Pia Lund (Strategy): We decided to raise Orbit premium prices by 12 percent in March.
"""

EMPLOYEES = [
    # name, title, dept, skills, responsibilities, capacity, manager
    ("Layla Mansour", "Head of Operations", "Operations", ["operations management", "customer onboarding", "process improvement"],
     ["customer onboarding", "operations planning"], 40, True),
    ("Omar Khalil", "Process Analyst", "Operations", ["process mapping", "onboarding process", "data analysis", "friction analysis"],
     ["onboarding process analysis"], 40, False),
    ("Rana Saleh", "Customer Support Lead", "Operations", ["support operations", "ticket routing", "support training", "SLA management"],
     ["support response time", "support team training"], 40, False),
    ("Nour Hamdan", "Program Coordinator", "Operations", ["project coordination", "meeting facilitation", "reporting"],
     ["cross-department coordination"], 32, False),
    ("Amal Youssef", "Marketing Director", "Marketing", ["marketing strategy", "brand", "campaign planning"],
     ["customer communication"], 40, True),
    ("Sara Haddad", "Content Strategist", "Marketing", ["knowledge base articles", "content writing", "Arabic copywriting",
     "video tutorials", "documentation"], ["customer education content"], 40, False),
    ("Ziad Barakat", "Digital Marketing Specialist", "Marketing", ["customer surveys", "analytics", "campaigns"],
     ["customer feedback surveys"], 40, False),
    ("Yousef Nasser", "Head of Technology", "Technology", ["software architecture", "platform strategy", "integration"],
     ["technology roadmap", "help center platform"], 40, True),
    ("Hiba Darwish", "Platform Engineer", "Technology", ["single sign-on", "SSO integration", "OIDC", "platform setup", "search"],
     ["customer portal SSO"], 40, False),
    ("Karim Aboud", "Software Developer", "Technology", ["web development", "API integration", "ticketing system", "automation"],
     ["ticketing system integration"], 40, False),
    ("Khaled Rahim", "Finance Manager", "Finance", ["budgeting", "license procurement", "cost analysis"],
     ["budget approval", "software licenses"], 40, True),
    ("Lina Sabbagh", "Financial Analyst", "Finance", ["cost analysis", "vendor evaluation", "financial reporting"],
     ["vendor cost evaluation"], 40, False),
]

USERS = [  # email, name, role, dept, employee name
    ("admin@nahda.example", "Mona Aziz", "org_admin", None, None),
    ("board@nahda.example", "Hassan Farouk", "executive", None, None),
    ("layla@nahda.example", "Layla Mansour", "dept_manager", "Operations", "Layla Mansour"),
    ("yousef@nahda.example", "Yousef Nasser", "dept_manager", "Technology", "Yousef Nasser"),
    ("amal@nahda.example", "Amal Youssef", "dept_manager", "Marketing", "Amal Youssef"),
    ("khaled@nahda.example", "Khaled Rahim", "dept_manager", "Finance", "Khaled Rahim"),
    ("organizer@nahda.example", "Nour Hamdan", "organizer", "Operations", "Nour Hamdan"),
    ("sara@nahda.example", "Sara Haddad", "employee", "Marketing", "Sara Haddad"),
    ("omar@nahda.example", "Omar Khalil", "employee", "Operations", "Omar Khalil"),
    ("hiba@nahda.example", "Hiba Darwish", "employee", "Technology", "Hiba Darwish"),
    ("viewer@nahda.example", "Tariq Selim", "viewer", None, None),
]

DEPTS = [("Operations", "العمليات", ["onboarding", "process", "support", "customer", "ticket", "sla", "training", "response"]),
         ("Marketing", "التسويق", ["content", "articles", "video", "tutorials", "campaign", "survey", "brand", "guides"]),
         ("Technology", "التقنية", ["platform", "sso", "integration", "system", "api", "portal", "search", "software"]),
         ("Finance", "المالية", ["budget", "cost", "license", "licenses", "procurement", "pricing", "vendor"])]

POLICIES = [
    ("auto_internal_reminders", "Send predefined internal deadline reminders to assignees (Slack DM + in-app).",
     {"allowed_tools": ["slack.send_message"], "allowed_kinds": ["reminder"], "channels": [], "frequency_days": 2,
      "days_before_due": 3, "internal_only": True}),
    ("escalate_overdue", "Notify the department manager when a task is overdue (no new commitments are created).",
     {"allowed_tools": ["slack.send_message"], "allowed_kinds": ["escalation"], "channels": [], "after_days_overdue": 2,
      "internal_only": True}),
    ("auto_reports", "Post weekly progress reports to #projects.",
     {"allowed_tools": ["slack.send_message"], "allowed_kinds": ["report"], "channels": ["#projects"], "internal_only": True}),
    ("auto_sync_status", "Synchronize task status (status field only) between the app and Jira.",
     {"allowed_tools": ["jira.update_issue"], "allowed_fields": ["status"]}),
]


def ensure_roles(db: Session) -> dict[str, Role]:
    perms = {}
    for k, desc in PERMISSIONS.items():
        p = db.scalar(select(Permission).where(Permission.key == k)) or Permission(key=k, description=desc)
        db.add(p)
        perms[k] = p
    db.flush()
    roles = {}
    for key, spec in ROLES.items():
        r = db.scalar(select(Role).where(Role.key == key))
        if not r:
            r = Role(key=key, name=spec["name"], description=f"scope: {spec['scope']}")
            db.add(r)
            db.flush()
            for pk in spec["permissions"]:
                db.add(RolePermission(role_id=r.id, permission_id=perms[pk].id))
        roles[key] = r
    db.flush()
    return roles


def _analyze_and_store(db: Session, m: Meeting, raw: str, accept_decisions: bool = True) -> None:
    segs = parse_transcript(raw)
    t = Transcript(meeting_id=m.id, version=1, source="seed", language="en", text=raw)
    for s in segs:
        t.segments.append(TranscriptSegment(idx=s.idx, start_sec=s.start_sec, speaker_label=s.speaker, text=s.text, language=s.language))
    db.add(t)
    db.flush()
    out = rule_based_analyze(segs, m.title)
    ar = AnalysisResult(org_id=m.org_id, meeting_id=m.id, analyzer=out.analyzer, prompt_version=PROMPT_VERSION,
                        executive_summary=out.analysis.executive_summary, summary_method=out.summary_method, language=out.language)
    db.add(ar)
    db.flush()
    by_idx = {s.idx: s for s in segs}
    for c in CATEGORIES:
        cat = CATEGORY_SINGULAR[c]
        for it in getattr(out.analysis, c):
            refs = [{"transcript_id": t.id, "segment": i, "timestamp": sec_to_ts(by_idx[i].start_sec), "speaker": by_idx[i].speaker,
                     "speaker_verified": False, "quote": by_idx[i].text[:300]} for i in it.segments if i in by_idx]
            item = ExtractedItem(org_id=m.org_id, meeting_id=m.id, analysis_id=ar.id, category=cat,
                                 statement_type=DEFAULT_STATEMENT_TYPE[cat], text=it.text, speaker_label=it.speaker,
                                 owner_hint=it.owner_hint, due_hint=it.due_hint, confidence=it.confidence, source_refs=refs,
                                 review_status="accepted" if accept_decisions and cat == "decision" else "pending")
            db.add(item)
            db.flush()
            if cat == "decision" and accept_decisions:
                store.index_record(db, m.org_id, "decision", item.id, m.title, it.text, meeting_id=m.id,
                                   department_id=m.department_id, source_ref={"refs": refs[:2]}, source_date=m.meeting_date,
                                   access_scope=m.confidentiality)
    store.index_meeting_segments(db, m, segs)
    m.status = "analysis_completed"


def seed_nahda(db: Session, roles: dict[str, Role]) -> Organization:
    org = Organization(name="Nahda Logistics (fictional)", slug="nahda", settings={
        "slack_channels": ["#projects", "#cx-team", "#support", "#tech", "#general"],
        "llm": {"preferred_provider": "auto", "allow_external_for_non_sensitive": False, "data_retention_days": 365}})
    db.add(org)
    db.flush()
    depts = {}
    for name, ar_name, kws in DEPTS:
        dd = Department(org_id=org.id, name=name, name_ar=ar_name, keywords=kws)
        db.add(dd)
        depts[name] = dd
    db.flush()
    emps = {}
    for name, title, dept, skills, resp, cap, mgr in EMPLOYEES:
        e = EmployeeProfile(org_id=org.id, department_id=depts[dept].id, full_name=name, job_title=title,
                            email=name.split()[0].lower() + "@nahda.example", skills=skills, responsibilities=resp,
                            capacity_hours_per_week=cap, slack_handle=name.split()[0].lower(), is_manager=mgr)
        db.add(e)
        emps[name] = e
    db.flush()
    for name, _, dept, *_rest in EMPLOYEES:
        if emps[name].is_manager:
            depts[dept].manager_employee_id = emps[name].id
    pw = hash_password(get_settings().demo_password)
    users = {}
    for email, name, role, dept, emp in USERS:
        u = User(email=email, name=name, password_hash=pw)
        db.add(u)
        db.flush()
        users[email] = u
        db.add(Membership(user_id=u.id, org_id=org.id, role_id=roles[role].id, department_id=depts[dept].id if dept else None,
                          employee_id=emps[emp].id if emp else None))
    for key, desc, cfg in POLICIES:
        db.add(AutomationPolicy(org_id=org.id, key=key, description=desc, config=cfg))
    for p in ("hr", "jira", "slack"):
        db.add(IntegrationConnection(org_id=org.id, provider=p, mode="demo", status="connected_demo",
                                     scopes=["read"] if p == "hr" else ["read", "write"]))
    db.flush()

    def meeting(title, days, dept, conf, raw, participants=()):
        m = Meeting(org_id=org.id, title=title, meeting_date=d(days), department_id=depts[dept].id if dept else None,
                    organizer_user_id=users["layla@nahda.example"].id, confidentiality=conf, source_type="seed", language="en")
        db.add(m)
        db.flush()
        for email in participants:
            db.add(MeetingParticipant(meeting_id=m.id, user_id=users[email].id, display_name=users[email].name))
        _analyze_and_store(db, m, raw)
        return m

    m_oct = meeting("Product & Support Sync — October", -66, "Operations", "organization", OCT_SYNC)
    meeting("Board Budget Review — September", -88, None, "organization", SEP_BOARD)
    meeting("Technology Architecture Review", -40, "Technology", "department", TECH_REVIEW)
    meeting("Confidential Organizational Planning", -20, None, "restricted", HR_RESTRICTED,
            participants=("board@nahda.example", "layla@nahda.example"))

    def project(key, title, dept, status, bg, start, end, owner, src=None):
        p = Project(org_id=org.id, key=key, title=title, background=bg, department_id=depts[dept].id, status=status,
                    start_date=d(start), end_date=d(end), owner_employee_id=emps[owner].id, timeline_confirmed=True,
                    objectives=[title], source_meeting_id=src, generated_by="seed", confidence=1.0)
        db.add(p)
        db.flush()
        return p

    hcr = project("HCR", "Help Center Revamp", "Technology", "on_hold",
                  "Replace the outdated FAQ page with a searchable customer help center. Put on hold in October until the "
                  "customer portal SSO upgrade is complete.", -120, 30, "Yousef Nasser", m_oct.id)
    sso = project("SSO", "Customer Portal SSO Upgrade", "Technology", "active",
                  "Migrate the customer portal login to OpenID Connect single sign-on.", -45, 50, "Yousef Nasser")
    rout = project("ROUT", "Q4 Warehouse Routing Optimization", "Operations", "active",
                   "Optimize warehouse pick routes to reduce dispatch time.", -70, 20, "Layla Mansour")
    db.add_all([Milestone(project_id=sso.id, title="OIDC login in staging", due_date=d(41), order=0),
                Milestone(project_id=sso.id, title="Production rollout", due_date=d(50), order=1),
                Milestone(project_id=rout.id, title="Pilot in Warehouse A", due_date=d(-3), status="completed", order=0)])

    def task(p, n, title, assignee, status, due, effort, progress=0, start=None, dept=None):
        t = Task(org_id=org.id, project_id=p.id, key=f"{p.key}-{n}", title=title, description=title,
                 assignee_id=emps[assignee].id if assignee else None, department_id=p.department_id if not dept else depts[dept].id,
                 priority="medium", estimated_effort_hours=effort, effort_confirmed=True, start_date=d(start if start is not None else due - 10),
                 due_date=d(due), dates_confirmed=True, approval_status="approved", execution_status=status, progress=progress,
                 acceptance_criteria=["Delivered and reviewed"], confidence=1.0)
        db.add(t)
        db.flush()
        return t

    task(hcr, 1, "Evaluate help center platforms", "Yousef Nasser", "completed", -70, 24, 100)
    task(hcr, 2, "Migrate FAQ content to the new help center", None, "not_started", 25, 40, dept="Marketing")
    s1 = task(sso, 1, "Define OIDC integration requirements", "Hiba Darwish", "completed", -20, 16, 100)
    s2 = task(sso, 2, "Upgrade customer portal SSO to OIDC", "Hiba Darwish", "in_progress", 41, 60, 45, start=-15)
    s3 = task(sso, 3, "Security testing of the SSO login flow", "Karim Aboud", "not_started", 48, 24, start=42)
    db.add_all([TaskDependency(task_id=s2.id, depends_on_task_id=s1.id), TaskDependency(task_id=s3.id, depends_on_task_id=s2.id)])
    task(rout, 1, "Map current pick routes in Warehouse A", "Omar Khalil", "completed", -30, 16, 100)
    task(rout, 2, "Deploy route optimization rules", "Yousef Nasser", "in_progress", 10, 40, 30)
    task(rout, 3, "Integrate routing rules with the warehouse system API", "Yousef Nasser", "not_started", 18, 40)
    task(rout, 4, "Train dispatch supervisors on new routes", "Rana Saleh", "in_progress", -5, 12, 60)  # overdue (demo)
    task(rout, 5, "Measure dispatch time after pilot", "Omar Khalil", "blocked", 6, 8, 10)
    db.flush()
    rout5 = db.scalar(select(Task).where(Task.key == "ROUT-5", Task.org_id == org.id))
    rout5.blocker_note = "Waiting for warehouse system data export access."
    # simulated Jira history + mappings for existing tasks
    for t in db.scalars(select(Task).where(Task.org_id == org.id)).all():
        st = {"completed": "Done", "in_progress": "In Progress", "blocked": "Blocked"}.get(t.execution_status, "To Do")
        db.add(SimJiraIssue(org_id=org.id, key=t.key, project_key=t.key.split("-")[0], summary=t.title, status=st,
                            assignee=next((e.full_name for e in emps.values() if e.id == t.assignee_id), ""), origin="seed",
                            due_date=t.due_date))
        db.add(ExternalMapping(org_id=org.id, provider="jira", local_type="task", local_id=t.id, external_id=t.key,
                               external_url=f"demo://jira/{t.key}", idempotency_key=f"seed:jira:{org.id}:{t.id}", simulated=True))
    for ch, author, text in [
        ("#cx-team", "rana", "Customers keep asking how to set up their accounts — our onboarding PDF is outdated."),
        ("#cx-team", "omar", "Onboarding for new business customers is averaging three weeks this quarter."),
        ("#support", "rana", "First response time was above 18 hours again this week because of onboarding questions."),
        ("#tech", "hiba", "SSO upgrade: OIDC login works in dev, staging rollout planned for late January."),
    ]:
        db.add(SimSlackMessage(org_id=org.id, channel=ch, author=author, text=text, kind="message", origin="seed"))
    db.flush()
    for p in (hcr, sso, rout):
        store.index_record(db, org.id, "project", p.id, f"Project {p.key}: {p.title}",
                           f"{p.title}. {p.background} Status: {p.status}.", department_id=p.department_id, source_date=p.start_date)
    for t in db.scalars(select(Task).where(Task.org_id == org.id)).all():
        store.index_record(db, org.id, "task", t.id, f"Task {t.key}: {t.title}",
                           f"{t.title}. Status: {t.execution_status}. Due {t.due_date}.", department_id=t.department_id)
    for msg in db.scalars(select(SimSlackMessage).where(SimSlackMessage.org_id == org.id)).all():
        store.index_record(db, org.id, "slack", msg.id, f"Slack {msg.channel}", msg.text, source_date=TODAY)
    return org


def seed_orbit(db: Session, roles: dict[str, Role]) -> Organization:
    org = Organization(name="Orbit Retail (fictional)", slug="orbit", settings={"slack_channels": ["#general"]})
    db.add(org)
    db.flush()
    dept = Department(org_id=org.id, name="Strategy", keywords=["pricing"])
    db.add(dept)
    db.flush()
    u = User(email="admin@orbit.example", name="Pia Lund", password_hash=hash_password(get_settings().demo_password))
    db.add(u)
    db.flush()
    db.add(Membership(user_id=u.id, org_id=org.id, role_id=roles["dept_manager"].id, department_id=dept.id))
    for key, desc, cfg in POLICIES:
        db.add(AutomationPolicy(org_id=org.id, key=key, description=desc, config=cfg))
    db.add(EmployeeProfile(org_id=org.id, department_id=dept.id, full_name="Pia Lund", job_title="Strategy Lead",
                           skills=["pricing"], capacity_hours_per_week=40))
    m = Meeting(org_id=org.id, title="Orbit Pricing Strategy", meeting_date=d(-10), department_id=dept.id,
                organizer_user_id=u.id, confidentiality="organization", source_type="seed")
    db.add(m)
    db.flush()
    _analyze_and_store(db, m, ORBIT)
    return org


def migrate() -> None:
    """Apply Alembic migrations (falls back to create_all only if Alembic files are missing)."""
    from pathlib import Path
    ini = Path(__file__).resolve().parent.parent / "alembic.ini"
    if not ini.exists():
        Base.metadata.create_all(engine)
        return
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "alembic"))
    command.upgrade(cfg, "head")


def run(reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    migrate()
    with SessionLocal() as db:
        if db.scalar(select(Organization).where(Organization.slug == "nahda")):
            print("seed: already present (use --reset to recreate)")
            return
        roles = ensure_roles(db)
        seed_nahda(db, roles)
        seed_orbit(db, roles)
        db.commit()
    print("seed: created fictional orgs 'nahda' and 'orbit'. Demo password:", "(DEMO_PASSWORD env)" if get_settings().demo_password != "demo1234" else "demo1234")


if __name__ == "__main__":
    run(reset="--reset" in sys.argv)
