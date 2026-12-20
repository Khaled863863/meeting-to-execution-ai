# Security and threat model

## Assets
Meeting content (possibly confidential), employee directory data, project plans, integration credentials,
and the ability to act in Jira/Slack on the organization's behalf.

## Controls (where they live)
| Threat | Control | Code | Test |
|---|---|---|---|
| Session theft / CSRF | httpOnly SameSite cookie, hashed session tokens, double-submit CSRF header, logout revocation | `security/auth.py` | `test_security.py` |
| Cross-tenant access / IDOR | org from session only; every query scoped by `ctx.org_id`; other-org ids → 404 | routers, `errors.py` | cross-org + IDOR tests |
| Privilege escalation | code-defined permission matrix; DB role rows can only narrow it; role changes need `users.manage` | `security/rbac.py` | permission-escalation test |
| Confidential meetings | organization / department / restricted; admins get no automatic access | `rbac.can_view_meeting` | restricted-meeting tests, e2e |
| Prompt injection (direct, in documents, in retrieved chunks) | content delimited as untrusted; regex scanner flags + security event; flagged chunks excluded from retrieval; the model cannot pick tools or recipients | `security/injection.py`, `ai/prompts/` | injection tests, eval |
| Unauthorized external actions | `ToolGateway.invoke`: allowlist → permission → strict schema → Slack recipient rules → approval hash/expiry or automation policy → idempotency → timeout → audit | `integrations/gateway.py` | unauthorized Jira/Slack/HR tests |
| Approval tampering / bypass | approval bound to SHA-256 of canonical payload; edits supersede; wrong approver 403, stale hash 409, expired 409 | `approvals.py` | approval-bypass tests |
| Sensitive HR data | payroll/medical tools not allowlisted; `include_salary` rejected by schema; directory-only profiles | `integrations/tools.py` | HR tests |
| Cache leakage | semantic cache keyed by user permission scope | `rag/qa.py` | cache-scoping test |
| Malicious uploads | size limit, extension + magic-byte checks, no execution | `ingestion.py` | upload tests |
| Abuse | per-user/IP rate limits (login, AI, general) | `security/ratelimit.py` | rate-limit test |
| Secrets in logs | redaction of tokens/passwords/keys before logging | `security/redaction.py` | redaction unit test |
| Data leaving the org | local LLM by default; external LLM only with `ALLOW_EXTERNAL_LLM=true` | `ai/llm.py` | — |
| MCP clients | identity fixed by server env, resolved server-side; same gateway; cannot approve | `integrations/mcp_server.py` | `test_mcp_server.py` |

## Known weaknesses
- Injection detection generalizes poorly (held-out 2/8 after the layered scanner, 0/8 before). It is a signal, not a control; the deterministic
  gateway and approvals are what prevent damage.
- Connected Jira/Slack/HR adapters are untested against real services.
- No MFA/SSO; demo password shared across fictional accounts.
