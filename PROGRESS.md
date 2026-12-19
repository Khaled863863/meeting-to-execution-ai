# PROGRESS

_Last updated: 2026-12-19 (session 1)_ — legend: [x] done + verified · [~] partial · [ ] pending

## Backend — complete, 53 pytest passing
- [x] Models (35 tables) + Alembic `0001_initial_schema` (`python -m app.seed` runs migrations, then seeds)
- [x] Session auth (httpOnly cookie, CSRF double-submit), RBAC matrix, org scoping, restricted meetings, rate limits
- [x] Ingestion (txt/md/vtt/srt/pdf/docx/pptx/csv/xlsx/audio) with magic-byte validation; transcript parsing
- [x] Analyzer: Ollama if reachable, else deterministic bilingual rule-based analyzer (labelled, not "AI")
- [x] RAG: hashing embeddings, permission-filtered hybrid retrieval, grounded Q&A with citations, scoped semantic cache
- [x] Planning: project generation, task decomposition, dependency/timeline validation (incl. window overload), assignment with explanations, duplicate/conflict detection
- [x] LangGraph workflow, 14 persisted stages, retry-from-stage, cancel, restart recovery, `completed_no_plan` outcome
- [x] ToolGateway (allowlist, permission, strict schema, Slack recipient rules, approval hash / automation policy, idempotency, timeout, audit); demo adapters (simulated) + connected adapters (UNVERIFIED, env creds)
- [x] Approvals bound to payload hash, expiry, supersede-on-edit; execution with idempotent partial-failure retry
- [x] Follow-up scheduler (reminders, overdue escalation, blockers, dependency monitoring, weekly reports)
- [x] Audit / security events / telemetry via background writer queue; redaction
- [x] Tests: `tests/test_e2e_workflow.py` (spec §23 scenario), `test_security.py` (15 adversarial), `test_reliability.py` (13), `test_units.py`
- [x] Evals: `python -m evals.run` → `evals/results/latest.json`, served at `GET /api/admin/evaluations`

## Latest measured eval (rule-based analyzer, 5 fictional cases)
decisions P=1.0 R=1.0 · action items P=0.857 R=0.923 · ideas P=0.889 R=1.0 · risks P=0.8 R=1.0 · citation validity 1.0 ·
unsupported items 0.0 · assignment dept 7/8 · timeline validation 5/5 · adversarial probes blocked 9/9 ·
injection regex: dev corpus 10/10 (tuned on it), **held-out 0/8, 1/8 false positive** → regex detection is weak;
deterministic gateway authorization is the real control. Do NOT tune on the held-out set.

## Pending (in order)
- [ ] Frontend (Next.js 15 at `frontend/`, deps installed): api client + i18n/RTL, layout, login, dashboard, meetings
      (new/record/upload/demo), meeting workspace, projects (Kanban/table/Gantt), approvals, knowledge, team,
      integrations, admin, notifications → Playwright e2e
- [ ] MCP server facade over ToolGateway (`app/integrations/mcp_server.py`)
- [ ] docker-compose (unverified: no Docker daemon here), `.env.example`
- [ ] Docs: README, docs/security.md (threat model), docs/demo-script.md, docs/database.md, limitations
- [ ] Copy demo files to `demo-data/`

## Notes for the next session
- Backend: `cd backend && .venv/bin/python -m app.seed --reset && .venv/bin/uvicorn app.main:app --port 8000`
- Demo logins (password `demo1234`): admin@, board@, layla@ (Ops mgr), yousef@, amal@, khaled@, organizer@, sara@, omar@, hiba@, viewer@ `nahda.example`; admin@orbit.example (2nd org)
- Frontend API base: Next rewrites `/api/*` → `http://localhost:8000/api/*` (same-origin cookies)
