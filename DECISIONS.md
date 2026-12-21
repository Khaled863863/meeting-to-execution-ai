# Architectural Decisions

Short ADR log. Newest at the bottom. Each entry: decision — reason — consequence.

1. **Modular monolith (FastAPI + Next.js).** Spec §27 prefers it; one deployable backend keeps
   authorization in one place. Heavy AI components sit behind provider interfaces and flags.
2. **SQLite default, PostgreSQL supported.** The cloud dev container has Postgres binaries but no
   pgvector and no Docker daemon. SQLAlchemy models are portable; Alembic migrations run on both.
   Docker Compose targets `pgvector/pgvector:pg16` (unverified here).
3. **Vector search in Python (numpy cosine over org-scoped rows) + keyword scoring = hybrid.**
   Works on both databases. Org/permission filtering happens in SQL *before* similarity, so
   unauthorized chunks never reach ranking or the LLM. pgvector index is a future optimisation.
4. **LLM: Ollama when reachable, otherwise a deterministic rule-based analyzer.** No model hosts are
   reachable here. The fallback is bilingual (EN/AR) pattern extraction with source references and
   is always labelled `rule_based` in data and UI — never "AI inference" (spec §26).
5. **Embeddings: Sentence-Transformers when installed and cached, otherwise `HashingEmbedder`**
   (deterministic char/word n-gram hashing, 384 dims). Quality is lower but fully local and free.
6. **Transcription: faster-whisper behind a flag.** If unavailable, the API returns an explicit
   `transcription_unavailable` status; the UI offers manual transcript entry or a labelled demo fixture.
7. **Orchestration: LangGraph `StateGraph` over persisted stages.** Each node checks the
   `workflow_runs.stages` record and skips completed stages, so retry/resume never restarts the
   whole pipeline. Cancellation is a DB flag checked between nodes.
8. **Auth: backend-issued opaque session tokens (hashed in DB) in httpOnly cookies + CSRF
   double-submit header**, instead of Auth.js — keeps every authorization decision server-side and
   avoids a second session system. Next.js proxies `/api/*` so cookies are first-party. OIDC is a
   documented extension point.
9. **Approvals bind to `sha256(canonical_json(payload))`.** Execution recomputes the hash; any edit
   supersedes the approval and creates a new pending one. Expiry, org and approver permission are
   checked deterministically.
10. **Single `ToolGateway` for all integration calls (UI, workflow, MCP server).** Tool registry
    declares schema, read/write class, permission, approval need, timeout. MCP server is a thin
    facade over the same gateway, so MCP cannot bypass policy.
11. **Demo mode persists simulated Jira issues / Slack messages in dedicated `sim_*` tables**, each
    marked simulated; connected adapters (Jira REST v3, Slack Web API, generic HR REST) exist but are
    labelled *unverified* until tested with real credentials.
12. **shadcn-style UI components hand-written** (Radix + CVA + Tailwind) because the shadcn registry
    host is unreachable; Recharts for charts.
13. **Langfuse/Promptfoo substituted** by internal `agent_events` telemetry + a deterministic eval
    runner (`backend/evals`); OpenTelemetry export optional via env.
14. **Dev tooling (not app dependencies):** RTK used explicitly without its global rewrite hook (keeps
    exact output for security/debug commands); Graphify code graph built locally (no LLM); GBrain
    keyless PGLite memory without hooks/MCP wiring. Repo docs remain the source of truth because the
    container (and `~/.gbrain`) is ephemeral.
15. **(2026-12-21) Providers are pluggable; the data policy stays in routing.** `app/ai/providers.py` only speaks HTTP
    (Ollama, any OpenAI-compatible API). Which provider may see which data is decided in `llm.route`. Meetings are
    sensitive, so a hosted model sees them only with `ALLOW_EXTERNAL_LLM=true` and `EXTERNAL_LLM_ALLOW_SENSITIVE=true`,
    the second flag being for fictional demo data only. `LLM_PROVIDER=rule_based` now blocks the hosted provider too
    (it used to block only Ollama). Presets fill URL and model; the key comes from env only.
16. **(2026-12-21) The model second opinion on injection can only add flags, and fails open.** A model can itself be
    injected, so it never un-blocks what the deterministic scanner blocked, and its ids are checked against the
    candidate list. If it is unavailable, analysis continues with a note; authorization never depends on it.
    Default `INJECTION_GUARD=grey` (only grey-zone segments) keeps the extra cost small on CPU laptops.
17. **(2026-12-21) Arabic rules match on mark-stripped text, items keep the original wording.** Harakat, tatweel and
    Arabic-Indic digits are normalised for matching only. The injection scanner also folds alef/ya/ta-marbuta in a
    separate variant, with the patterns folded the same way. Dev corpus v3 was written without reading the held-out
    set, and the held-out score was measured once after tuning (unchanged at 2/8).
