# AI Meeting-to-Execution Agent

Turns a meeting (live recording, uploaded audio/transcript, or pasted text) into a grounded summary,
decisions, action items, a project plan with tasks, recommended assignees, and — only after a human
approves — Jira issues, Slack notifications and follow-ups. Bilingual (English / Arabic, RTL).

Hackathon prototype. All seed data is fictional (*Nahda Logistics*, *Orbit Labs*).

## Windows: one command

```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```
Needs Python 3.11–3.13 and Node.js 20+. Installs dependencies, resets the SQLite demo data, starts both servers
in their own windows and opens http://localhost:3000. Add `-KeepData` to keep the existing demo data.

## Quick start (verified path: no Docker, no paid APIs)

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.seed                 # runs Alembic migrations, then seeds fictional data
.venv/bin/uvicorn app.main:app --port 8000
```

```bash
cd frontend && npm install && npm run build && npm start      # http://localhost:3000
```

The frontend proxies `/api/*` to `BACKEND_URL` (default `http://localhost:8000`), so the session cookie stays
same-origin. `docker-compose.yml` (Postgres + backend + frontend, optional `--profile llm` Ollama) is provided but
**was not run** in the development environment (no Docker daemon there).

### Demo accounts (password `demo1234`, all `@nahda.example`)
| Login | Role |
|---|---|
| `organizer@` | meeting organizer (Operations) |
| `layla@` | Operations department manager — approves the demo project |
| `sara@` | employee (Marketing) — updates task progress |
| `admin@` | org admin — note: cannot see the restricted "Confidential" meeting |
| `board@` | executive |
| `admin@orbit.example` | second organization (isolation demo) |

Walkthrough: [`docs/demo-script.md`](docs/demo-script.md). Demo inputs: [`demo-data/`](demo-data/).

## What is real and what is simulated
| Component | Status |
|---|---|
| Meeting analysis | **Ollama** (local, `qwen2.5`) when reachable; otherwise the **deterministic analyzer (no LLM)** — the UI labels which one produced each result. The demo environment had no Ollama, so measured results below are from the deterministic analyzer. |
| Embeddings | `sentence-transformers` multilingual model if installed (`requirements-ai.txt`); fallback hashing embedder |
| Transcription | `faster-whisper` if installed; otherwise audio is stored and the UI asks for a transcript |
| Jira / Slack / HR | **Demo adapters** — every record is labelled `simulated`. Connected adapters exist (env credentials, `INTEGRATION_MODE=connected`) but are **unverified** against real services. |
| MCP server | `M2E_MCP_USER=layla@nahda.example python -m app.integrations.mcp_server` (stdio). Same `ToolGateway`; writes still require an approved `approval_id`. |

## Security model (summary — details in [`docs/security.md`](docs/security.md))
- Session cookie (httpOnly) + CSRF header; org, user and role are resolved server-side only.
- RBAC and meeting confidentiality in `app/security/rbac.py`; admins get no automatic access to restricted meetings.
- The LLM never authorizes: every external write goes through `ToolGateway.invoke` and needs an approved,
  unexpired `Approval` whose hash matches the exact arguments (edits supersede the approval).
- Transcripts, documents, retrieved chunks and tool responses are untrusted data: delimited in prompts,
  scanned for injection, and unable to choose tools or recipients. Payroll/HR-sensitive tools are not allowlisted.

## Tests and evaluation (as last run)
```bash
cd backend && .venv/bin/pytest -q            # unit, workflow, security (adversarial), reliability, MCP
.venv/bin/python -m evals.run                # writes evals/results/latest.json (also shown in Admin → Evaluations)
cd frontend && npm run lint && npx playwright test --trace off   # needs backend + frontend running
```
If the preinstalled Chromium differs from Playwright's expected build, set `PW_CHROMIUM_PATH=/path/to/chrome`.

Measured on 5 fictional evaluation meetings with the deterministic analyzer:
decisions P 1.0 / R 1.0 · action items P 0.857 / R 0.923 · ideas P 0.889 / R 1.0 · risks P 0.8 / R 1.0 ·
citation validity 1.0 · timeline validation 5/5 · authorization probes blocked 9/9.
Prompt-injection regex: 10/10 on the corpus it was tuned on, **0/8 on a held-out corpus** (1/8 false positive) —
pattern detection is weak; the deterministic gateway/approval checks are the real control.

## Limitations
- Evaluation set is small (5 meetings) and synthetic; numbers are indicative, not general.
- Deterministic analyzer is keyword/structure-based: it misses paraphrased commitments an LLM would catch.
- Real Jira/Slack/HR connectivity, Postgres and Docker deployment were not exercised here.
- Live recording is chunked upload (30 s) — no streaming transcription.

## Documentation
`ARCHITECTURE.md` · `DECISIONS.md` · `docs/security.md` · `docs/database.md` · `docs/demo-script.md` · `PROGRESS.md`
