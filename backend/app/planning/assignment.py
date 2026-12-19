"""Explainable assignment recommendations from authorized work information only:
department, job role, documented skills, responsibilities, existing assignments, capacity.
No protected characteristics, personal data, personality inference or performance scoring."""
from __future__ import annotations

from dataclasses import dataclass

from app.ai.textutil import normalize, tokens

MIN_SCORE = 0.3


@dataclass
class Recommendation:
    employee_id: int | None
    department_id: int | None
    score: float
    explanation: str
    candidates: list[dict]


def infer_department(text: str, departments: list[dict]) -> tuple[int | None, float]:
    """Pick department by explicit mention, then keyword overlap."""
    low = normalize(text)
    for d in departments:
        if normalize(d["name"]) in low.split() or (d.get("name_ar") and normalize(d["name_ar"]) in low):
            return d["id"], 1.0
    toks = set(tokens(text))
    best, best_s = None, 0.0
    for d in departments:
        kws = set(tokens(" ".join(d.get("keywords", []))))
        s = len(toks & kws) / (len(kws) ** 0.5) if kws else 0
        if s > best_s:
            best, best_s = d["id"], s
    return best, best_s


def _skill_overlap(task_toks: set[str], skills: list[str]) -> list[str]:
    matched = []
    for sk in skills:
        st = set(tokens(sk))
        if st and (st <= task_toks or len(st & task_toks) >= max(1, len(st) // 2 + (len(st) > 2))):
            matched.append(sk)
    return matched


def recommend(task_text: str, employees: list[dict], departments: list[dict], workload_hours: dict[int, float],
              owner_hint: str | None = None, dept_hint_id: int | None = None) -> Recommendation:
    dept_id, dept_conf = (dept_hint_id, 1.0) if dept_hint_id else infer_department(task_text, departments)
    task_toks = set(tokens(task_text))
    dept_names = {d["id"]: d["name"] for d in departments}
    scored = []
    for e in employees:
        if not e.get("is_active", True):
            continue
        reasons, score = [], 0.0
        skills = _skill_overlap(task_toks, e.get("skills", []))
        if skills:
            score += min(0.45, 0.2 * len(skills))
            reasons.append(f"has documented skills in {', '.join(skills[:3])}")
        resp = _skill_overlap(task_toks, e.get("responsibilities", []))
        if resp:
            score += 0.2
            reasons.append(f"is responsible for {resp[0]}")
        if dept_id and e.get("department_id") == dept_id:
            score += 0.2 * max(dept_conf, 0.5)
            reasons.append(f"belongs to the {dept_names.get(dept_id, 'relevant')} department")
        if owner_hint and normalize(owner_hint).split()[0] == normalize(e["full_name"]).split()[0]:
            score += 0.45
            reasons.insert(0, "explicitly committed to this work in the meeting")
        cap = e.get("capacity_hours_per_week")
        load = workload_hours.get(e["id"], 0.0)
        if cap:
            util = load / (cap * 2)  # open estimated hours vs two-week capacity
            if util > 1.0:
                score -= 0.3
                reasons.append(f"WARNING: open estimated work ({load:.0f}h) exceeds two-week capacity — possible overload")
            elif util > 0.75:
                score -= 0.1
                reasons.append(f"has a high existing workload ({load:.0f}h open)")
            else:
                reasons.append(f"has available capacity ({load:.0f}h open of {cap * 2:.0f}h per two weeks)")
        else:
            reasons.append("workload information is not available")
        if score > 0:
            scored.append({"employee_id": e["id"], "name": e["full_name"], "job_title": e.get("job_title", ""),
                           "department_id": e.get("department_id"), "score": round(score, 3), "reasons": reasons})
    scored.sort(key=lambda c: -c["score"])
    top = scored[:3]
    if top and top[0]["score"] >= MIN_SCORE:
        best = top[0]
        expl = (f"Recommended {best['name']} ({best['job_title']}) because this employee "
                + "; ".join(best["reasons"]) + ". This is a recommendation; a manager must approve it.")
        return Recommendation(best["employee_id"], best["department_id"] or dept_id, best["score"], expl, top)
    if dept_id:
        return Recommendation(None, dept_id, 0.0,
                              f"Employee information is insufficient for a confident match; recommended the "
                              f"{dept_names.get(dept_id, '')} department and left the task unassigned.", top)
    return Recommendation(None, None, 0.0, "Insufficient information to recommend an owner or department; "
                                           "left unassigned for manager decision.", top)
