"""Project proposal + task decomposition from reviewed meeting outcomes (deterministic, evidence-backed).
Unknown deadlines/effort/resources are labelled proposed; nothing is invented about people."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.ai.textutil import jaccard, keywords, normalize
from app.planning.dates import next_business_day, parse_due

PROJECT_VERB = re.compile(
    r"\b(launch|build|create|implement|establish|develop|redesign|set up|introduce|roll out|deploy|start)\s+"
    r"(?:an?\s+|the\s+|our\s+)?(.+?)(?=,|\.|;| by | for | to reduce| to improve| and reduce| building| rather than|$)", re.I)
AR_PROJECT_VERB = re.compile(r"(إطلاق|إنشاء|بناء|تطوير|تقليل|تحسين)\s+(.+?)(?=[،.]| خلال| بحلول|$)")
HOLD_RX = re.compile(r"\b(on hold|postpone|defer|not (to )?proceed|cancel|reject|keep .* on hold)\b|تأجيل|إيقاف", re.I)
LEAD_RX = re.compile(
    r"^(decision\s*:\s*)?(we agreed to|we decided to|we will|we need to|we have to|we should|i will|i'll|i can|"
    r"my team will|let'?s|please|the team will|(\w+\s){0,2}needs? to|(\w+\s){0,2}has to|(\w+\s){0,2}will)\s+", re.I)
AR_LEAD_RX = re.compile(r"^(نحتاج إلى|نحتاج الى|يجب|سأقوم ب|سأقوم|سأتولى|سأعمل على|اتفقنا على|قررنا)\s*")
TAIL_RX = re.compile(r"(,?\s*so\s+(we|marketing|that).*$|\s+by\s+(next|the end|end|january|february|march|april|may|june|july|"
                     r"august|september|october|november|december|monday|tuesday|wednesday|thursday|friday|q[1-4]|\d).*$|"
                     r"\s+before the end of.*$|\s+بحلول.*$|\s+خلال.*$)", re.I)
EFFORT_RULES = [(r"\b(build|implement|integrat|develop|set up|deploy|platform|system|نظام|تطوير|بناء)", 40),
                (r"\b(draft|write|articles?|content|video|tutorial|مقالات|محتوى)", 32),
                (r"\b(map|analy[sz]e|audit|identify|research|review|مراجعة|تحليل)", 16),
                (r"\b(confirm|approve|budget|schedule|align|ميزانية)", 6),
                (r"\b(train|training|تدريب)", 16),
                (r"\b(redesign|checklist|process|rules|قواعد)", 24)]
VERBS = {"map", "identify", "draft", "write", "record", "build", "set", "create", "review", "publish", "train", "deliver",
         "confirm", "align", "define", "update", "launch", "integrate", "test", "measure", "prepare", "design", "redesign"}
AR_MASDAR = ("تدريب", "إعداد", "تحديث", "مراجعة", "نشر", "تطوير", "تصميم", "إطلاق")
PRIORITY_HIGH = re.compile(r"\b(urgent|critical|asap|blocker|immediately)\b|عاجل|فوري", re.I)
DEP_PATTERNS = [
    (re.compile(r"can'?t\s+(?P<dep>.+?)\s+until\s+(?P<pre>.+)", re.I), False),
    (re.compile(r"(?P<dep>.+?)\s+depends on\s+(?P<pre>.+)", re.I), False),
    (re.compile(r"(?P<pre>.+?)\s+before\s+(?P<dep>.+?)\s+can\b.*", re.I), False),
    (re.compile(r"(?P<dep>.+?)\s+(after|once)\s+(?P<pre>.+)", re.I), False),
    (re.compile(r"(?P<dep>.+?)\s*يعتمد على\s*(?P<pre>.+)"), False),
]


@dataclass
class TaskDraft:
    ref: int
    title: str
    description: str
    objective: str
    source_item_ids: list[int]
    source_refs: list[dict]
    owner_hint: str | None
    dept_hint: str | None
    due: date | None
    dates_confirmed: bool
    effort: float
    priority: str
    confidence: float
    acceptance: list[str]
    indicators: list[str]
    statement_type: str
    subtasks: list[str] = field(default_factory=list)
    start: date | None = None
    depends_on: list[int] = field(default_factory=list)
    external_deps: list[dict] = field(default_factory=list)


def _cap(s: str) -> str:
    s = s.strip(" .،:-")
    return s[:1].upper() + s[1:] if s else s


def clean_title(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^decision\s*:\s*", "", t, flags=re.I)
    t = LEAD_RX.sub("", t)
    t = AR_LEAD_RX.sub("", t)
    t = TAIL_RX.sub("", t)
    t = re.sub(r"^(to|and)\s+", "", t, flags=re.I)
    t = re.sub(r"\s+and (reduce|increase|improve)\b.*$", "", t, flags=re.I)
    if len(t) > 80 and "," in t[20:]:
        t = t[: t.index(",", 20)]
    if len(t) > 80 and "،" in t[20:]:
        t = t[: t.index("،", 20)]
    return _cap(t)[:120]


def _phrase(text: str) -> str | None:
    m = PROJECT_VERB.search(text) or AR_PROJECT_VERB.search(text)
    if not m:
        return None
    ph = m.group(2).strip()
    ph = re.sub(r"\s+(for|with) (our |the )?customers?$", "", ph, flags=re.I)
    return " ".join(w if w.isupper() else (w[:1].upper() + w[1:]) for w in ph.split()[:7])


def _effort(text: str) -> float:
    for rx, h in EFFORT_RULES:
        if re.search(rx, text, re.I):
            return float(h)
    return 16.0


def _dept_from_label(label: str | None, departments: list[dict]) -> str | None:
    if not label:
        return None
    m = re.search(r"\(([^)]+)\)", label)
    if m:
        for d in departments:
            if normalize(d["name"]) == normalize(m.group(1)):
                return d["name"]
    return None


def _dept_from_text(text: str, departments: list[dict]) -> str | None:
    first = normalize(text).split()[:3]
    for d in departments:
        if normalize(d["name"]) in first:
            return d["name"]
    return None


def _metric_sentences(items: list[dict]) -> list[str]:
    out = []
    for it in items:
        if re.search(r"\d", it["text"]) and re.search(r"(reduce|increase|improve|from .* to|target|%|hours|days|تقليل|ساعات|أيام|الهدف)", it["text"], re.I):
            out.append(it["text"].rstrip("."))
    return out


def _split_subtasks(title: str) -> list[str]:
    parts = re.split(r"\s+and\s+", title)
    if len(parts) == 2 and parts[1].split()[0].lower() in VERBS and len(parts[0].split()) >= 2:
        return [_cap(parts[0]), _cap(parts[1])]
    for m in AR_MASDAR:
        idx = title.find(" و" + m)
        if idx > 0:
            return [_cap(title[:idx]), _cap(title[idx + 2:])]
    return []


def build_plan(items: list[dict], meeting: dict, departments: list[dict], existing_tasks: list[dict]) -> dict:
    """items: [{id, category, text, statement_type, speaker_label, owner_hint, due_hint, confidence, source_refs}]"""
    ref_date: date = meeting["meeting_date"]
    decisions = [i for i in items if i["category"] == "decision"]
    actionable_decisions = [d for d in decisions if not HOLD_RX.search(d["text"])]
    held = [d for d in decisions if HOLD_RX.search(d["text"])]
    work = [i for i in items if i["category"] in ("commitment", "action_item")]
    insights = [i for i in items if i["category"] == "insight"]
    risks = [i for i in items if i["category"] == "risk"]
    questions = [i for i in items if i["category"] == "question"]

    # ---- title from the most connected actionable decision(s)
    def connectivity(d):
        return sum(1 for o in items if o is not d and jaccard(d["text"], o["text"]) > 0.08)
    ranked = sorted([d for d in actionable_decisions if _phrase(d["text"])], key=connectivity, reverse=True)
    phrases = [p for p in (_phrase(d["text"]) for d in ranked) if p]
    if phrases:
        title = phrases[0] if len(phrases) == 1 or len(phrases[0]) + len(phrases[1]) > 70 else f"{phrases[0]} & {phrases[1]}"
    else:
        topic = next((i["text"] for i in items if i["category"] == "topic"), None)
        title = topic or f"Initiative from {meeting['title']}"
    # ---- tasks
    drafts: list[TaskDraft] = []
    task_decisions = [d for d in actionable_decisions if PROJECT_VERB.search(d["text"])
                      and not any(jaccard(d["text"], w["text"]) > 0.3 for w in work)]
    candidates = work + task_decisions
    for it in candidates:
        t = clean_title(it["text"])
        if len(t) < 6 or any(jaccard(t, d.title) > 0.6 for d in drafts):
            continue
        due = parse_due(it.get("due_hint"), ref_date)
        effort = _effort(it["text"])
        best_dec = max(actionable_decisions, key=lambda d: jaccard(d["text"], it["text"]), default=None)
        objective = (best_dec["text"] if best_dec and jaccard(best_dec["text"], it["text"]) > 0.05
                     else f"Deliver the outcome stated in the meeting: {it['text']}")
        metrics = [m for m in _metric_sentences(insights + decisions) if jaccard(m, it["text"]) > 0.05]
        acceptance = [f"Deliverable completed as described: \"{t}\"",
                      "Output reviewed and accepted by the responsible department lead",
                      "Evidence (document, link or Jira issue) attached to the task"]
        if re.search(r"\b(articles?|content|guides?|tutorials?)\b|مقالات", it["text"], re.I):
            acceptance.append("Content available in English and Arabic and published in the knowledge center")
        if re.search(r"\b(platform|system|integration|sso)\b|نظام", it["text"], re.I):
            acceptance.append("Functionality tested end-to-end in a staging environment")
        drafts.append(TaskDraft(
            ref=len(drafts), title=t, description=it["text"], objective=objective, source_item_ids=[it["id"]],
            source_refs=it["source_refs"], owner_hint=it.get("owner_hint") if it["category"] == "commitment" else it.get("owner_hint"),
            dept_hint=_dept_from_text(it["text"], departments) or _dept_from_label(it.get("speaker_label"), departments),
            due=due, dates_confirmed=due is not None, effort=effort,
            priority="high" if PRIORITY_HIGH.search(it["text"]) or (due and (due - ref_date).days <= 14) else "medium",
            confidence=round(it["confidence"] * (0.95 if it["category"] == "commitment" else 0.85), 2),
            acceptance=acceptance, indicators=metrics[:2] or ["Completed by the proposed deadline"],
            statement_type=it["statement_type"], subtasks=_split_subtasks(t)))
    # ---- dependencies from dependency statements (risks + action items)
    dep_sources = risks + work + decisions
    for src in dep_sources:
        for rx, _ in DEP_PATTERNS:
            m = rx.search(src["text"])
            if not m:
                continue
            dep_txt, pre_txt = m.group("dep"), m.group("pre")
            dep_t = max(drafts, key=lambda d: jaccard(d.title + " " + d.description, dep_txt), default=None)
            pre_t = max(drafts, key=lambda d: jaccard(d.title + " " + d.description, pre_txt), default=None)
            ext = max(existing_tasks, key=lambda e: jaccard(e["title"], pre_txt), default=None)
            if ext and jaccard(ext["title"], pre_txt) >= 0.2 and dep_t and jaccard(dep_t.title + " " + dep_t.description, dep_txt) > 0.05:
                if not any(x["task_id"] == ext["id"] for x in dep_t.external_deps):
                    dep_t.external_deps.append({"task_id": ext["id"], "key": ext["key"], "title": ext["title"],
                                                "due_date": ext.get("due_date"),
                                                "reason": src["text"], "source_refs": src["source_refs"]})
            elif dep_t and pre_t and dep_t is not pre_t and jaccard(dep_t.title + " " + dep_t.description, dep_txt) > 0.05 \
                    and jaccard(pre_t.title + " " + pre_t.description, pre_txt) > 0.05 and pre_t.ref not in dep_t.depends_on \
                    and dep_t.ref not in pre_t.depends_on:
                dep_t.depends_on.append(pre_t.ref)
            if dep_t and (dep_t.depends_on or dep_t.external_deps):
                break
    # ---- schedule: explicit dates kept; others proposed after prerequisites
    start0 = next_business_day(ref_date)
    by_ref = {d.ref: d for d in drafts}

    def finish(d: TaskDraft, seen=()) -> date:
        if d.due:
            return d.due
        st = start0
        for p in d.depends_on:
            if p not in seen and p in by_ref:
                st = max(st, next_business_day(finish(by_ref[p], seen + (d.ref,))))
        for x in d.external_deps:
            if x.get("due_date"):
                st = max(st, next_business_day(x["due_date"]))
        d.start = st
        d.due = st + timedelta(days=max(3, int(d.effort / 6 * 1.4)))
        return d.due
    for d in drafts:
        finish(d)
        if not d.start:
            d.start = max(start0, d.due - timedelta(days=max(2, int(d.effort / 6 * 1.4))))
    # ---- project fields
    metrics = [re.sub(r"^(we agreed to|we decided to|اتفقنا على|قررنا)\s*", "", m, flags=re.I) for m in _metric_sentences(actionable_decisions)]
    baselines = [f"Baseline: {m}" for m in _metric_sentences(insights)]
    resources = [f"(unconfirmed) {i['text']}" for i in work + questions
                 if re.search(r"\b(budget|licen[cs]es?|headcount|vendor|tools?)\b|ميزانية", i["text"], re.I)]
    all_due = [d.due for d in drafts if d.due]
    end = max(all_due) if all_due else ref_date + timedelta(days=60)
    phases = ["Phase 1 — Analysis & preparation", "Phase 2 — Build & content", "Phase 3 — Launch & measure"]
    ordered = sorted(drafts, key=lambda d: d.due or end)
    n = max(1, len(ordered))
    milestone_of = {}
    milestones = []
    for pi, ph in enumerate(phases):
        group = ordered[pi * n // 3:(pi + 1) * n // 3]
        if not group:
            continue
        milestones.append({"title": ph + " (proposed)", "due_date": max(g.due for g in group), "order": pi})
        for g in group:
            milestone_of[g.ref] = len(milestones) - 1
    project = {
        "title": title[:300],
        "background": (f"Proposed from the meeting \"{meeting['title']}\" on {ref_date.isoformat()}, based on "
                       f"{len(actionable_decisions)} confirmed decision(s) and {len(work)} action item(s)/commitment(s)."
                       + (f" Decisions recorded but excluded from scope (on hold): {'; '.join(h['text'] for h in held)}." if held else "")),
        "problem_statement": " ".join(i["text"] for i in insights[:2]) or "Not stated explicitly in the source (to be confirmed).",
        "objectives": [d["text"] for d in actionable_decisions],
        "expected_outcomes": ([f"Target: {_cap(m)}" for m in metrics[:4]] + baselines[:3]) or ["(proposed) Outcomes to be defined by the owner"],
        "scope": "In scope: " + "; ".join(d.title for d in drafts) + (". Out of scope: items on hold." if held else "."),
        "resources": resources or ["Not specified in the source — to be confirmed"],
        "risks": [r["text"] for r in risks],
        "dependencies": [r["text"] for r in risks if re.search(r"depend|until|before|يعتمد", r["text"], re.I)],
        "success_criteria": [_cap(m) for m in metrics[:4]] or ["(proposed) All approved tasks completed by their deadlines"],
        "start_date": start0, "end_date": end,
        "source_refs": [ref for d in actionable_decisions for ref in d["source_refs"]],
        "confidence": round(sum(d.confidence for d in drafts) / len(drafts), 2) if drafts else 0.3,
        "keywords": keywords(" ".join(d["text"] for d in decisions), 6),
    }
    return {"project": project, "tasks": drafts, "milestones": milestones, "milestone_of": milestone_of}
