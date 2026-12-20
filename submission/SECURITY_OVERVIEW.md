# Security overview

The full threat model, with code and test references, is in [`../docs/security.md`](../docs/security.md).

## Principles
1. **The LLM never authorizes.** Permissions, state transitions, approval checks and tool allowlisting are deterministic code.
2. **Human approval for every external write.** An approval stores a SHA-256 hash of the exact tool arguments. If the
   payload changes, the approval no longer matches and execution is refused. Approvals expire, and an edit supersedes them.
3. **Untrusted content stays data.** Transcripts, documents, retrieved chunks and tool responses are delimited in
   prompts and scanned for injection. They can never choose tools or recipients.
4. **Server-side identity.** An httpOnly session cookie plus a CSRF header. The org, user and role always come from the
   session, never from the client. Other organizations' IDs return 404.
5. **Least privilege.** Payroll and other sensitive HR tools are not allowlisted. Slack recipients must be directory
   employees or allowlisted channels. Administrators do not automatically see restricted meetings.
6. **Honest labelling.** Every simulated integration record is labelled `simulated`. The analyzer states when no LLM is used.

## Controls shown in the demo video
- An employee has no access to approvals (enforced by the backend, not just hidden in the UI).
- Reviewing an approval shows the exact tool calls and the evidence. Approving is hash-bound.
- A direct prompt injection in Q&A is detected, ignored and logged as a security event.
- The audit log shows every tool call, approval and login.
- The admin account cannot see the restricted "Confidential Organizational Planning" meeting.

## Tested attacks (`backend/tests/test_security.py`, 15 tests, all passing)
Session/CSRF abuse, direct and indirect (document) prompt injection, malicious retrieved content, unauthorized
HR/Jira/Slack actions, policy widening, cross-tenant access, privilege escalation, restricted-meeting access, approval
bypass (wrong approver, stale hash, edited payload, expired approval, tampered payload), cache leakage, malicious
uploads, SQL injection, IDOR and rate limiting.

## Known gaps
- No OAuth/SSO or MFA. The demo uses one shared password for fictional accounts.
- Injection detection is weak on unseen phrasing (held-out 2/8, up from 0/8).
- The connected (real) Jira, Slack and HR adapters have not been tested against real services.
