"""Duplicate initiative, related-task and conflicting-decision detection. Produces suggestions only —
nothing is merged or overwritten without an authorized human decision."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.embeddings import cosine_matrix, get_embedder
from app.ai.textutil import jaccard
from app.models import KnowledgeChunk, Project, SimJiraIssue, Task

HOLD = re.compile(r"\b(on hold|postpone|deferred|defer|paused|reject|cancel|not (to )?proceed|stop)\w*|تأجيل|إيقاف", re.I)
GO = re.compile(r"\b(launch|proceed|start|build|approve|go ahead|resume|create|implement)\w*|إطلاق|البدء|اعتماد", re.I)

DUP_THRESHOLD = 0.42
RELATED_THRESHOLD = 0.22


def _sim(a_vec, b_vecs, a_txt, b_txts):
    cos = cosine_matrix(a_vec, b_vecs)
    return [0.6 * float(c) + 0.4 * jaccard(a_txt, t) for c, t in zip(cos, b_txts)]


def detect(db: Session, org_id: int, project: Project, tasks: list[Task], decision_texts: list[str],
           meeting_id: int | None) -> dict:
    emb = get_embedder()
    p_text = f"{project.title}. {' '.join(project.objectives or [])}"
    p_vec = emb.embed([p_text])[0]
    others = db.scalars(select(Project).where(Project.org_id == org_id, Project.id != project.id,
                                              Project.status != "rejected")).all()
    out: dict = {"duplicates": [], "related": [], "task_matches": [], "conflicts": []}
    if others:
        o_txt = [f"{o.title}. {o.background} {' '.join(o.objectives or [])}" for o in others]
        sims = _sim(p_vec, emb.embed(o_txt), p_text, o_txt)
        for o, s in sorted(zip(others, sims), key=lambda x: -x[1]):
            rec = {"id": o.id, "key": o.key, "title": o.title, "status": o.status, "score": round(s, 3)}
            if s >= DUP_THRESHOLD:
                out["duplicates"].append({**rec, "relation": "possible_duplicate"})
            elif s >= RELATED_THRESHOLD:
                out["related"].append({**rec, "relation": "related"})
    # task-level matches against existing tasks and Jira issues
    existing = db.scalars(select(Task).where(Task.org_id == org_id, Task.project_id != project.id)).all()
    jira = db.scalars(select(SimJiraIssue).where(SimJiraIssue.org_id == org_id)).all()
    if tasks and (existing or jira):
        cand_txt = [t.title for t in existing] + [j.summary for j in jira]
        cand_meta = [{"type": "task", "id": t.id, "key": t.key, "title": t.title, "status": t.execution_status} for t in existing] + \
                    [{"type": "jira", "id": j.id, "key": j.key, "title": j.summary, "status": j.status} for j in jira]
        cand_vecs = emb.embed(cand_txt)
        for t in tasks:
            sims = _sim(emb.embed([t.title])[0], cand_vecs, t.title, cand_txt)
            best = max(range(len(sims)), key=lambda i: sims[i])
            if sims[best] >= 0.4:
                out["task_matches"].append({"task_id": t.id, "task_key": t.key, "task_title": t.title,
                                            "match": cand_meta[best], "score": round(sims[best], 3)})
    # conflicting historical decisions
    hist = db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.org_id == org_id, KnowledgeChunk.source_type == "decision",
                                                  KnowledgeChunk.meeting_id != (meeting_id or -1))).all()
    if hist and decision_texts:
        h_vecs = [h.embedding for h in hist]
        for d in decision_texts:
            sims = _sim(emb.embed([d])[0], h_vecs, d, [h.text for h in hist])
            for h, s in zip(hist, sims):
                if s < 0.2:
                    continue
                if (HOLD.search(h.text) and GO.search(d) and not HOLD.search(d)) or (GO.search(h.text) and HOLD.search(d)):
                    out["conflicts"].append({"new_decision": d, "historical_decision": h.text, "meeting_id": h.meeting_id,
                                             "meeting_title": h.title, "date": h.source_date.isoformat() if h.source_date else None,
                                             "score": round(s, 3),
                                             "explanation": "A previous decision points in a different direction "
                                                            "(e.g. on hold vs. proceed). Confirm the earlier decision is superseded."})
    if out["duplicates"]:
        top = out["duplicates"][0]
        out["recommendation"] = "link_to_existing"
        out["explanation"] = (f"The proposal closely matches existing project {top['key']} \"{top['title']}\" "
                              f"(status: {top['status']}). Recommended: link to or extend it instead of creating a duplicate "
                              f"initiative. A human must decide; nothing is merged automatically.")
    elif out["related"]:
        out["recommendation"] = "create_new_and_link"
        out["explanation"] = "Related initiatives exist; create the new project and link them for traceability."
    else:
        out["recommendation"] = "create_new"
        out["explanation"] = "No similar existing initiative found."
    return out
