# PROGRESS

_Last updated: 2026-12-19 (session 1, final)_ — legend: [x] done + verified · [~] partial · [ ] pending

## Status: demo complete — backend 58 pytest passing, frontend built, Playwright e2e 2 passed
- [x] Backend (all spec modules): auth/CSRF/RBAC/org scoping, ingestion, analyzer (Ollama | deterministic), RAG + grounded Q&A,
      planning/assignment/validation, LangGraph 14-stage pipeline, ToolGateway + approvals, follow-up scheduler, observability
- [x] Alembic `0001_initial_schema`; `python -m app.seed` migrates then seeds fictional data
- [x] Tests: e2e workflow, `test_security.py` (15 adversarial), `test_reliability.py` (13), `test_units.py`, `test_mcp_server.py` (5)
- [x] Evals: `python -m evals.run` → `evals/results/latest.json`, shown in Admin → Evaluations
- [x] Frontend (Next.js 15): login, dashboard, meetings (demo/paste/upload/record), workspace, projects (Kanban/table/Gantt),
      approvals, tasks, knowledge, team, notifications, integrations, admin; EN/AR + RTL; `e2e/demo.spec.ts`
- [x] MCP server `app/integrations/mcp_server.py` (stdio; identity from `M2E_MCP_USER`; same gateway) — smoke-tested with an MCP client
- [x] `docker-compose.yml` + Dockerfiles (**unverified**: no Docker daemon), `.env.example`, README, `docs/`, `demo-data/`

## Hackathon submission (2026-12-19)
- [x] `submission/`: overview, demo guide, architecture status, security, evaluation, 19 screenshots, thumbnail, email draft
- [x] Demo video made automatically (`submission/video-tooling/`); videos hosted on a private Claude artifact page (GitHub releases were refused for this session type), not in git
- [ ] Repository is private and the artifact page is owner-only: both must be shared before judges can open them

## Latest measured eval (rule-based analyzer, 5 fictional cases)
decisions P=1.0 R=1.0 · action items P=0.857 R=0.923 · ideas P=0.889 R=1.0 · risks P=0.8 R=1.0 · citation validity 1.0 ·
unsupported items 0.0 · assignment dept 7/8 · timeline validation 5/5 · adversarial probes blocked 9/9 ·
injection regex: dev corpus 10/10 (tuned on it), **held-out 0/8, 1/8 false positive** → regex detection is weak;
deterministic gateway authorization is the real control. Do NOT tune on the held-out set.

## Possible next work (not required for the demo)
- Run docker-compose and connected Jira/Slack adapters against real services (both unverified)
- Better injection detection (classifier) — held-out regex score is 0/8
- Larger, non-synthetic evaluation set; LLM-backed eval run when Ollama is available
- Streaming transcription for live recording

## Notes for the next session
- Backend: `cd backend && .venv/bin/python -m app.seed --reset && .venv/bin/uvicorn app.main:app --port 8000`
- Demo logins (password `demo1234`): admin@, board@, layla@ (Ops mgr), yousef@, amal@, khaled@, organizer@, sara@, omar@, hiba@, viewer@ `nahda.example`; admin@orbit.example (2nd org)
- Frontend API base: Next rewrites `/api/*` → `http://localhost:8000/api/*` (same-origin cookies)
- e2e: start backend (fresh seed) + `npm start`, then `PW_CHROMIUM_PATH=/opt/pw-browsers/chromium-1243/chrome-linux64/chrome npx playwright test --trace off`
