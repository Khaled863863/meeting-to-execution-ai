# Database

SQLAlchemy 2 models in `backend/app/models.py`; schema managed by Alembic (`backend/alembic/versions/`).
SQLite by default, PostgreSQL via `DATABASE_URL=postgresql+psycopg://…`. Embeddings are stored as JSON arrays
(no pgvector dependency); retrieval scores in Python after permission filtering.

| Area | Tables |
|---|---|
| Tenancy & identity | `organizations`, `users`, `memberships` (user ↔ org, role, department, employee), `auth_sessions` (hashed token, CSRF token, expiry, revocation) |
| Authorization | `roles`, `permissions`, `role_permissions` (can only narrow the code matrix in `security/rbac.py`) |
| People | `departments`, `employee_profiles` (work-relevant fields only — no payroll/medical/protected data) |
| Meetings | `meetings` (confidentiality: organization / department / restricted), `meeting_participants`, `recordings`, `transcripts`, `transcript_segments` |
| Knowledge | `documents`, `knowledge_chunks` (text, embedding, source refs, `flagged_injection`), `semantic_cache` (keyed by permission-scope hash) |
| Analysis | `analysis_results` (provider, prompt version, security findings), `extracted_items` (decision/action/idea/risk… with citations, review state) |
| Planning | `projects`, `milestones`, `tasks`, `task_dependencies` |
| Approvals & execution | `approvals` (payload, `payload_hash`, expiry, supersedes, status), `external_mappings` (idempotency: local entity ↔ external id), `integration_connections` |
| Demo adapters | `sim_jira_issues`, `sim_slack_messages` (every row labelled simulated) |
| Follow-up | `notifications`, `notification_preferences`, `followup_schedules`, `automation_policies`, `progress_reports` |
| Workflow | `workflow_runs` (status + per-stage JSON: attempts, error, timing) |
| Observability | `agent_events`, `audit_logs`, `security_events`, `evaluation_results` |

Every org-owned table carries `org_id`; API queries filter on the server-resolved `ctx.org_id`, and
fetch-by-id helpers return 404 for other organizations.
