# Implementation Plan

Order follows `PROJECT_SPEC.md §24`. Priority: a complete, honest end-to-end workflow before polish.
Done items move to `PROGRESS.md`; rationale lives in `DECISIONS.md`; structure in `ARCHITECTURE.md`.

## Phase 1 — Foundation
- Models + Alembic migration; org workspaces, departments, roles/permissions
- Session auth, CSRF, rate limiting, security headers, RBAC + org isolation + confidential meetings
- Fictional seed: "Nahda Logistics" (4 departments, 12 employees, history) + second org for isolation tests
- Next.js layout, login, navigation, i18n (EN/AR, RTL)

## Phase 2 — Core AI workflow
- Meetings CRUD; upload validation + extraction (txt/md/vtt/srt/pdf/docx/pptx/csv/xlsx)
- Browser recording + transcription provider; transcript segments (speaker labels unverified)
- 10-category structured analysis (schema-validated); edit/accept/reject/regenerate
- Project + task generation with source references

## Phase 3 — Organizational intelligence
- Chunking, embeddings, permission-filtered hybrid retrieval, grounded Q&A with citations
- Duplicate / related / conflicting-decision detection; link-or-create suggestion
- Assignment recommendations with explanations; dependency cycles, schedule/overload warnings

## Phase 4 — Execution and integrations
- Approval center (hash-bound, expiring, scoped, supersede on edit)
- Tool registry + gateway; HR (read-only), Jira, Slack adapters (demo + connected); MCP server
- Follow-up scheduler: reminders, overdue/blockers, escalation, weekly report

## Phase 5 — Security and reliability
- Injection detection/quarantine + adversarial tests; scoped semantic cache; model router
- Observability view; per-stage retry/resume/cancel; eval dataset + measured report

## Phase 6 — Polish
- Dashboard charts, Kanban, Gantt view, evidence views; demo + security demo; Playwright e2e
- Docs: README, docs/database.md, docs/security.md, docs/demo-script.md, feature status
