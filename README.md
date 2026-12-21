# Meeting to Execution

**An AI agent that turns meeting discussions into approved, assigned and tracked work, with humans in control.**
English and Arabic (RTL). Runs free and offline. Hackathon prototype with fictional data only (*Nahda Logistics*).

[![Demo video](submission/thumbnail.png)](https://claude.ai/artifact/FwN3vp9mfY6FkdBZGeb7zj)

▶ **Demo video `demo-final.mp4` (3:10) and highlights (0:46), captioned, with background music:** [watch here](https://claude.ai/artifact/FwN3vp9mfY6FkdBZGeb7zj): a live recording of the running app in demo mode.
Submission materials: [`submission/`](submission/).

> **Current demo mode, stated plainly:** by default, analysis uses the **deterministic analyzer, with no LLM**. The model
> paths (local Ollama and any OpenAI-compatible hosted API) are tested against fake servers (wiring, citation checks,
> fallback), but no real model has been run or evaluated here. To try a real model: `start-demo.ps1 -WithOllama`
> (local, free) or `start-demo.ps1 -WithApi` (hosted, your own key, fictional demo data only). **HR, Jira and Slack are
> simulated adapters**, and every record they produce is labelled `simulated`.

## Problem
Decisions made in meetings get lost. Action items stay in notes, owners are unclear, earlier projects and decisions
are forgotten, and nobody follows up. AI summarizers add unsupported text, and if they are allowed to act, they can
act without permission.

## Solution
**Capture → Analyze → Remember → Plan → Assign → Approve → Execute → Follow up.**
Cited decisions, actions, ideas and risks; organizational memory that finds related work and conflicting earlier
decisions; a draft project with tasks, dependencies and recommended owners (with reasons); a manager's approval bound
to the exact payload; execution through a policy-enforcing tool gateway (also exposed over MCP); and background
reminders, escalation and reports.

## Key differentiators
- **Evidence over eloquence**: every item cites its transcript line (measured citation validity 1.00).
- **Organizational memory**: detects duplicate or related projects and conflicts with earlier decisions.
- **Humans authorize, code enforces**: the LLM never authorizes. Approvals are hash-bound and expiring, tools are
  allowlisted, and everything is audited.
- **Honest labelling**: no-LLM mode and simulated integrations are shown in the UI. Weak results are published too.
- **Arabic as a first-class language**: Arabic and mixed-language transcripts, plus a full RTL interface.

## Screenshots
| | |
|---|---|
| ![Executive dashboard](submission/screenshots/01-executive-dashboard.png) Executive dashboard | ![Outcomes](submission/screenshots/04-decisions-actions-ideas.png) Cited decisions, actions and ideas |
| ![Memory](submission/screenshots/06-organizational-memory-conflicts.png) Related project and conflict | ![Project draft](submission/screenshots/07-project-tasks-assignees.png) Tasks and recommended owners |
| ![Approval](submission/screenshots/08-approval-review.png) Hash-bound human approval | ![Jira](submission/screenshots/09-simulated-jira.png) Simulated Jira issues |
| ![Q&A](submission/screenshots/15-grounded-qa-citations.png) Grounded Q&A with citations | ![Arabic](submission/screenshots/19-arabic-rtl.png) Arabic, right to left |

All 19 screenshots are in [`submission/screenshots/`](submission/screenshots/), captured automatically from the running app.

## Architecture
```mermaid
flowchart LR
  IN[Meeting input] --> AN[Analysis<br/>LLM router → deterministic fallback]
  AN --> MEM[Organizational memory · RAG]
  MEM --> PLAN[Project & tasks]
  PLAN --> ASG[Assignment]
  ASG --> APR{{Human approval<br/>hash-bound}}
  APR --> GW[Tool gateway<br/>allowlist · RBAC · schema · audit]
  MCP[MCP server] --> GW
  GW --> HR[HR] & JI[Jira] & SL[Slack]
  GW --> FU[Follow-up]
```
Status per component (working / simulated / partial / unverified / not implemented):
[`submission/ARCHITECTURE.md`](submission/ARCHITECTURE.md). Pipeline and trust boundaries: [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Technology stack
| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, LangGraph (14-stage persisted pipeline), MCP Python SDK |
| Data | SQLite (demo) / PostgreSQL (unverified), permission-filtered hybrid retrieval |
| AI (optional, local) | Ollama (`qwen2.5`), sentence-transformers, faster-whisper. Deterministic analyzer as the fallback. |
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS 4, Recharts, English/Arabic i18n with RTL |
| Quality | pytest, Playwright, evaluation runner (`backend/evals`) |

## Security architecture
- Session cookie (httpOnly) plus CSRF header. Org, user and role are resolved server-side; other orgs' IDs return 404.
- RBAC and meeting confidentiality. Administrators get no automatic access to restricted meetings.
- Every external write goes through `ToolGateway.invoke`: allowlist → permission → strict schema → recipient rules →
  hash-bound approval → idempotency → timeout → audit.
- Untrusted content (transcripts, documents, retrieved chunks, tool output) is delimited, scanned and never chooses tools.
- Details: [`submission/SECURITY_OVERVIEW.md`](submission/SECURITY_OVERVIEW.md) · threat model: [`docs/security.md`](docs/security.md).

## Results (as measured, 2026-12-19; tests and injection scanner updated 2026-12-20 and 2026-12-21)
- **194/194 backend tests pass** (including 15 adversarial security tests, 13 reliability tests, 99 injection tests,
  20 LLM-path and provider tests against fake servers, and 17 Lebanese Arabic tests). **2/2 Playwright e2e tests
  passed on 2026-12-19** (frontend unchanged since).
- Evaluation on 5 fictional meetings, deterministic analyzer: decisions P/R 1.00/1.00 · action items 0.857/0.923 ·
  ideas 0.889/1.00 · risks 0.80/1.00 · citation validity 1.00 · conflicts 5/5 · timeline checks 5/5 ·
  **authorization probes blocked 9/9**.
- Prompt-injection scanner (layered: hidden-text normalisation, Arabic mark stripping and letter folding, weak-signal
  scoring; v3 adds Lebanese Arabic, Arabizi, markdown exfiltration, fake tool calls and approval-field injection):
  10/10, 24/24 and 24/24 (0/44 false positives) on the three corpora it was tuned on, **2/8 on the held-out corpus**
  (unchanged by v3), 1/8 false positive. Detection is still weak on unseen phrasing, which is why a model second opinion
  now reviews grey-zone segments when an LLM is in use (it can only add flags). The approval gate is the real control.
- Lebanese-dialect meetings (deterministic analyzer): a fictional municipality meeting and an unseen marketing meeting
  now yield all 7 item types with owners and dates such as «قبل ١٥ آذار» (the unseen one gave 3/7 before).

Full table: [`submission/EVALUATION_RESULTS.md`](submission/EVALUATION_RESULTS.md).

## Installation
**Windows (one command):** Python 3.11–3.13 and Node.js 20+ required.
```powershell
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```
This installs dependencies, resets the SQLite demo data, starts both servers and opens http://localhost:3000.

**macOS / Linux:**
```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
LLM_PROVIDER=rule_based .venv/bin/python -m app.seed --reset          # migrations + fictional data
LLM_PROVIDER=rule_based EMBEDDING_PROVIDER=hashing .venv/bin/uvicorn app.main:app --port 8000
```
```bash
cd frontend && npm ci && npm run build && npm start                  # http://localhost:3000
```
Optional: `docker-compose.yml` (PostgreSQL, unverified) and `.env.example` (no secrets).

**Choosing the model (`LLM_PROVIDER` in `backend/.env`):**

| Setting | What runs | Data policy |
|---|---|---|
| `rule_based` | deterministic analyzer, no model | nothing leaves the machine |
| `ollama` | local model through Ollama (`ollama pull qwen2.5:3b`) | nothing leaves the machine |
| `external` | any OpenAI-compatible API: `EXTERNAL_LLM_PRESET=gemini`, `groq`, `openrouter` or `openai`, plus `EXTERNAL_LLM_API_KEY` | meetings go out only if `ALLOW_EXTERNAL_LLM=true` **and** `EXTERNAL_LLM_ALLOW_SENSITIVE=true` (fictional demo data only) |
| `auto` (default) | Ollama, then hosted (if allowed), then deterministic | as above |

`python -m app.ai.check` prints what would be used (the key is never printed); `--call` sends one fictional
two-line meeting to that model. Every failure falls back to the labelled deterministic analyzer.
MCP server: `M2E_MCP_USER=layla@nahda.example python -m app.integrations.mcp_server`.

## Demo credentials (fictional, password `demo1234`)
`board@` executive · `organizer@` meeting organizer · `layla@` Operations manager (approver) · `sara@` employee ·
`admin@` org admin. All are `@nahda.example`; `admin@orbit.example` belongs to a second org (isolation).
Walkthrough: [`submission/DEMO_GUIDE.md`](submission/DEMO_GUIDE.md).

## Known limitations
- The demo runs without an LLM by default. The Ollama and hosted-API paths are covered by tests with fake servers, but a
  real model has not been run or evaluated here.
- HR, Jira and Slack are simulated. The connected adapters have not been tested against real services. There is no OAuth.
- Audio transcription needs the optional faster-whisper package. Live recording uploads 30-second chunks (no streaming STT).
- The evaluation set is small and synthetic. The injection scanner catches only 2/8 unseen attacks; the model second
  opinion is untested with a real model.
- Docker Compose and PostgreSQL have not been verified. There is no public hosted demo (free hosts require account registration).

## Roadmap
1. Run and evaluate the local LLM path (Ollama `qwen2.5`) against the same gold set.
2. Verify the real Jira and Slack connectors with OAuth, in a sandbox workspace.
3. Measure the model second opinion on injection with a real model, on a fresh held-out set.
4. Expand the evaluation set (20–30 meetings, more Arabic and indirect commitments).
5. Streaming transcription, calendar integration, SSO/MFA, and a hosted demo.

## Repository map
`backend/` API, pipeline, security, integrations, tests, evals · `frontend/` Next.js app and e2e tests ·
`docs/` security, database, demo script · `submission/` hackathon materials and video tooling · `demo-data/` sample inputs.
