# PROGRESS

_Last updated: 2026-12-21 (session 3, branch `claude/aim-ready`)_ — legend: [x] done + verified · [~] partial · [ ] pending

## Status: demo complete — backend 194 pytest passing (58 at the end of session 1), frontend built, Playwright e2e 2 passed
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

## Session 2 (2026-12-20), branch `claude/day2-hardening`, draft PR
- [x] Injection scanner is layered: known phrasings, the same phrasings on de-obfuscated variants (invisible chars,
      Cyrillic/Greek look-alikes, spaced-out letters, l33t, base64), and a weak-signal score. New tuning corpus
      `evals/injection_dev_v2.json` (24/24, 0/24 FP). Held-out measured once after the change: **2/8** (was 0/8), FP 1/8.
      No new flags on the 130 demo/eval transcript lines. Do NOT tune on the held-out set.
- [x] `tests/test_llm_path.py`: Ollama path against a fake server (valid output used, bad citations dropped, flagged
      segments kept out of the prompt, invalid output retried then fallback, unreachable → fallback, sensitive data never
      routed external). Still no real model run.
- [x] `start-demo.ps1 -WithOllama`: uses a running local Ollama model if present, otherwise says so and stays deterministic.
      Not run on Windows from here (no PowerShell in the container).
- [x] Backend 85/85 pytest. Frontend unchanged; Playwright not re-run this session.

## Session 3 (2026-12-21), branch `claude/aim-ready`, draft PR (preparing the AIM Weekend application)
- [x] Pluggable providers (`app/ai/providers.py`): Ollama, any OpenAI-compatible API via env key (presets gemini, groq,
      openrouter, openai), deterministic fallback. `LLM_PROVIDER=external`; `EXTERNAL_LLM_ALLOW_SENSITIVE` for fictional
      demo data only. `python -m app.ai.check [--call]`. `start-demo.ps1 -WithApi` reads the key from `backend\.env`
      (script parsed with PowerShell 7 here; not run on Windows).
- [x] Injection scanner v3: Arabic mark stripping + letter folding, Lebanese Arabic, Arabizi, French/Spanish, markdown
      exfiltration, fake tool calls, approval-field injection, prompt/config exfiltration; three false positives fixed.
      `evals/injection_dev_v3.json`: 24/24, 0/44 FP (was 4/24, 2/24 FP before v3). Held-out measured once: **2/8, FP 1/8,
      unchanged**. 130 demo/eval lines: same 2 intended flags as before.
- [x] `app/security/llm_guard.py`: model second opinion on grey-zone segments when a model is in use; can only add
      flags; fails open with a note. `INJECTION_GUARD=off|grey|all`. Tested with a fake model only.
- [x] Lebanese / Levantine Arabic in the rule-based analyzer and date parser (dialect cues, Syriac month names,
      weekdays, الجاي/بكرا). `demo-data/municipality_meeting_lebanese.txt`. Unseen Lebanese meeting: 7/7 types (3/7 before).
      English/MSA eval numbers unchanged.
- [x] `PITCH.md`: pitch, demo script, draft application answers (marked as drafts for Khaled to rewrite).
- [x] Backend 194/194 pytest. Frontend unchanged; Playwright not re-run.

## Possible next work (not required for the demo)
- Run docker-compose and connected Jira/Slack adapters against real services (both unverified)
- Measure the model second opinion with a real model on a fresh held-out injection set (regex held-out is 2/8)
- Larger, non-synthetic evaluation set; LLM-backed eval run when Ollama is available
- Streaming transcription for live recording

## Notes for the next session
- Backend: `cd backend && .venv/bin/python -m app.seed --reset && .venv/bin/uvicorn app.main:app --port 8000`
- Demo logins (password `demo1234`): admin@, board@, layla@ (Ops mgr), yousef@, amal@, khaled@, organizer@, sara@, omar@, hiba@, viewer@ `nahda.example`; admin@orbit.example (2nd org)
- Frontend API base: Next rewrites `/api/*` → `http://localhost:8000/api/*` (same-origin cookies)
- e2e: start backend (fresh seed) + `npm start`, then `PW_CHROMIUM_PATH=/opt/pw-browsers/chromium-1243/chrome-linux64/chrome npx playwright test --trace off`
