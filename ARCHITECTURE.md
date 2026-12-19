# Architecture

```mermaid
flowchart LR
  UI[Next.js UI<br/>EN/AR, RTL] -->|/api proxy, cookie + CSRF| API[FastAPI routers]
  API --> SEC[security: sessions, RBAC,<br/>rate limit, injection scan]
  API --> WF[workflow: LangGraph pipeline]
  WF --> AI[ai: router → Ollama | rule-based<br/>embeddings, transcription, prompts]
  WF --> RAG[rag: chunk, embed, hybrid retrieve]
  WF --> PLAN[planning: projects, tasks,<br/>assignment, dependency checks]
  WF --> APPR[approvals]
  APPR --> GW[ToolGateway<br/>schema · permission · approval · audit · timeout · idempotency]
  MCP[MCP server] --> GW
  FU[follow-up scheduler] --> GW
  GW --> HR[HR adapter<br/>read-only]
  GW --> JIRA[Jira adapter]
  GW --> SLACK[Slack adapter]
  API & WF & GW --> DB[(SQLite / PostgreSQL)]
  WF & GW --> OBS[observability:<br/>agent_events, audit_logs, security_events]
```

## Meeting pipeline (one `workflow_runs` row, persisted per stage)

```mermaid
flowchart TD
  A[1 validate + ingest] --> B[2 transcribe / extract]
  B --> C[3 analyze meeting]
  C --> D[4 retrieve org knowledge]
  D --> E[5 classify decisions & commitments]
  E --> F[6 generate project]
  F --> G[7 decompose tasks]
  G --> H[8 recommend assignees]
  H --> I[9 duplicate & conflict detection]
  I --> J[10 security & policy evaluation]
  J --> K[11 human approval: create Approval rows → status awaiting_approval]
  K -.manager approves in Approval Center.-> L[12 external tool execution via gateway]
  L --> M[13 follow-up scheduling]
  M --> N[14 reporting]
```

Stages 1–11 run automatically (spec §15 automatic actions). The graph pauses at 11; stages 12–14
run when approvals execute. Every stage writes status/attempts/error to `workflow_runs.stages` so a
failed stage is retried alone.

## Trust boundaries
- Browser ↔ API: session cookie (httpOnly) + CSRF header; org/role resolved server-side only.
- API ↔ LLM: untrusted content wrapped in `<untrusted_source>` blocks; outputs validated by Pydantic
  schemas; LLM output can only *propose* — it never authorizes.
- Gateway ↔ external systems: allowlisted tools only, argument schemas, recipients validated against
  org directory/channel allowlist, approval hash check, audit + security log on rejection.

## Module map
See `CLAUDE.md` (layout). Data model: `docs/database.md`. Threat model: `docs/security.md`.
