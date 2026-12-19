# CLAUDE.md — Permanent development instructions

Project: **AI Meeting-to-Execution Agent** (hackathon prototype).

| File | Holds | Read when |
|---|---|---|
| `PROGRESS.md` | current state, blockers, next steps | **first, every session** |
| `IMPLEMENTATION_PLAN.md` | remaining tasks by phase | picking next work |
| `ARCHITECTURE.md` | components, pipeline, trust boundaries | touching cross-module code |
| `DECISIONS.md` | why things are the way they are | before changing a design choice |
| `PROJECT_SPEC.md` | full requirements (long) | only the relevant § via `grep -n` / `graphify section` |

Update `PROGRESS.md` at the end of every work session and before context compaction.

## Layout

```
backend/            FastAPI modular monolith (Python 3.11+)
  app/api/          HTTP routers (thin; call services)
  app/security/     auth sessions, CSRF, RBAC, rate limiting, injection detection, redaction
  app/ai/           LLM providers, router, rule-based analyzer, embeddings, transcription, prompts, cache
  app/rag/          ingestion, chunking, hybrid retrieval, grounded Q&A
  app/planning/     project generation, task decomposition, assignment, dependency/timeline validation
  app/workflow/     LangGraph-orchestrated meeting pipeline with persisted stage state
  app/integrations/ tool registry, policy-enforcing gateway, HR/Jira/Slack adapters (demo + connected), MCP server
  app/followup/     background scheduler, reminders, escalation, reports
  app/observability metrics, agent events, audit + security logs
  alembic/          database migrations
  tests/            pytest (unit, integration, security, reliability)
  evals/            evaluation dataset + deterministic runner
frontend/           Next.js 15 + TypeScript + Tailwind (shadcn-style components written locally)
docs/               architecture, database, security/threat model, demo script, status
```

## Commands

```bash
# backend
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/alembic upgrade head && .venv/bin/python -m app.seed      # migrate + fictional seed data
.venv/bin/uvicorn app.main:app --reload --port 8000
.venv/bin/pytest -q                                                   # all backend tests
.venv/bin/python -m evals.run                                         # measured evaluation report
# frontend
cd frontend && npm install && npm run dev                             # http://localhost:3000
npm run build && npm run lint
npx playwright test --trace off                                      # e2e (backend + frontend running)
```

## Non-negotiable rules

1. **Authorization lives in the backend.** Every router uses `get_ctx` (session → user → active
   membership → org). Never trust org/user/role IDs sent by the client. All queries are scoped by
   `ctx.org_id`; fetch-by-id helpers return 404 for other orgs (no IDOR leaks).
2. **The LLM never authorizes anything.** Permission checks, state transitions, approval validation and
   tool allowlisting are deterministic code in `app/security/rbac.py`, `app/approvals.py`,
   `app/integrations/gateway.py`.
3. **All external writes go through `ToolGateway.invoke`** with a matching, unexpired, approved
   `Approval` whose `payload_hash` equals the hash of the exact arguments (except tools explicitly
   covered by an enabled automation policy, e.g. internal reminders).
4. **Untrusted content** (transcripts, documents, retrieved chunks, tool responses) is data. It is
   wrapped in delimiters in prompts, scanned by `security/injection.py`, and can never choose tool
   recipients or approve actions.
5. **Never present simulated activity as real.** Demo adapters label every record `simulated`;
   the rule-based analyzer is labelled "deterministic analyzer (no LLM)" — never "AI inference".
6. **No secrets in code or frontend.** Credentials come from environment variables only
   (`.env`, never committed). Logs pass through `security/redaction.py`.
7. **No real employee data.** Seed data is fictional (Nahda Logistics).
8. Never fabricate test or evaluation results — report what the commands print.
9. Administrators do not automatically see `restricted` meetings; access requires participation or
   an explicit grant.

## Conventions

- Python: type hints, Pydantic v2 schemas in `app/schemas.py`, SQLAlchemy 2.0 style, services raise
  `HTTPException` only in the API layer or via `app/errors.py` helpers.
- New tables → add model in `app/models.py` **and** an Alembic migration (`alembic revision --autogenerate`).
- Prompts are versioned files in `app/ai/prompts/` (`PROMPT_VERSION` constant bumps on change).
- Frontend: all API calls via `src/lib/api.ts` (adds CSRF header, credentials). All user-facing strings
  through `src/lib/i18n.tsx` (English + Arabic, RTL aware).
- Commit working milestones on branch `claude/optimistic-fermi-c7iak2`; run `pytest` first.
- Token efficiency: targeted reads (line ranges / graphify lookups), never re-read PROJECT_SPEC.md whole, targeted tests while developing, full suite at milestones.

## Dev tooling (optional, not app dependencies) — setup: `scripts/dev-tools-setup.sh`

PATH: `export PATH=$HOME/.local/bin:$HOME/.bun/bin:$PATH`
- **Graphify** — code graph in `graphify-out/` (gitignored, excludes per `.graphifyignore`).
  Before broad scans: `graphify def NAME`, `graphify callers NAME`, `graphify outline FILE`,
  `graphify query "<question>"`. After significant changes: `graphify update .` (local, no LLM).
- **RTK** — compress noisy output explicitly: `rtk git log`, `rtk git diff`, `rtk pytest -q`,
  `rtk npm run build`. No global rewrite hook is installed (decision 14). Use raw commands when
  debugging needs full output.
- **GBrain** — keyless memory (`~/.gbrain`, ephemeral container): `gbrain put projects/m2e/<topic> < note.md`,
  `gbrain search "<words>"`. Repo docs stay the source of truth; mirror only durable discoveries.
- **Superpowers skills** — use selectively: systematic-debugging for failures,
  verification-before-completion before claiming done, TDD for security/approval logic.
