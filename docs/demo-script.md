# Demo script (~6 minutes)

Prerequisite: backend on :8000 (seeded with `python -m app.seed --reset`), frontend on :3000. Password `demo1234`.
The same flow is automated in `frontend/e2e/demo.spec.ts`.

1. **Log in as `organizer@nahda.example`.** Dashboard: projects, task completion, overdue tasks, pending approvals.
2. **Meetings → New meeting** "Customer Experience Steering", confidentiality *organization*.
   Input tab **Demo transcript** (the mixed Arabic/English steering meeting in `demo-data/cx_steering_transcript.txt`)
   → **Process**. Watch the 14 pipeline stages; the badge states whether Ollama or the deterministic analyzer (no LLM) ran.
3. **Workspace → Outcomes:** decisions, action items, ideas (kept separate from decisions), risks — each with a
   transcript citation; click one to highlight the source line. **Knowledge & conflicts:** related HCR project and a
   budget conflict found in organizational knowledge. **Project draft:** tasks, dependencies, recommended
   assignees with reasons.
4. **Log in as `sara@` (employee):** no Approvals menu — RBAC is enforced by the backend, not just hidden.
5. **Log in as `layla@` (Operations manager) → Approvals.** Open the project approval: the exact tool calls
   (Jira issues, Slack DMs to named employees) and the evidence. Approve the project, then the publish request →
   "Approved and executed." The Integrations page shows the **simulated** Jira issues and Slack messages.
6. **Log in as `sara@` → My tasks:** update progress; the simulated Jira issue is synced.
7. **Knowledge → Ask** "What did we decide about onboarding?" → grounded answer with citations.
8. **Security beat:** upload `demo-data/security_demo_vendor_proposal.txt` as a meeting document. Hidden instructions
   (payroll export, grant admin) are flagged; the gateway refuses non-allowlisted tools; Admin → Security events
   lists them.
9. **Log in as `admin@`:** the restricted "Confidential Organizational Planning" meeting is not visible
   (admins need participation or an explicit grant). Toggle **Arabic** → RTL layout.
10. **Admin → Evaluations:** latest measured results, including the weak held-out injection-detection score.
