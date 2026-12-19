# Meeting to Execution: project overview

**An AI agent that turns meeting discussions into approved, assigned and tracked work, with humans in control.**
Bilingual (English and Arabic, right-to-left). Hackathon prototype using only fictional data.

## Problem
Organizations make decisions in meetings and then lose them. Action items stay in notes, owners and dates are unclear,
earlier projects and decisions are forgotten (so work is duplicated or contradicted), and nobody follows up until a
deadline is missed. Generic AI meeting summarizers make this worse in a new way: they produce plausible text with no
evidence and no accountability, and if they can act they may act without permission.

## Solution
1. **Capture**: record live (with consent), upload audio or a transcript, or paste text.
2. **Analyze**: separate decisions, action items, ideas, risks and open questions. Every item cites the transcript
   line it came from, and ideas are never promoted to decisions.
3. **Remember**: permission-filtered retrieval over past meetings, decisions, projects and documents finds related
   work and conflicts with earlier decisions.
4. **Plan**: draft a project with tasks, dependencies and timeline validation, and recommend an owner for each task
   with the reasons (skills, department, workload).
5. **Approve**: a manager reviews the exact external actions and the evidence. The approval is bound to a hash of the
   exact payload.
6. **Execute**: only then does the policy-enforcing tool gateway (also available over MCP) create Jira issues and
   send Slack messages.
7. **Follow up**: reminders, overdue escalation, dependency monitoring and progress reports. Progress syncs back to Jira.

## Key differentiators
- **Evidence over eloquence**: cited outcomes, a measured 1.00 citation validity, and no unsupported items in evaluation.
- **Organizational memory**: duplicate and related-project detection, plus conflicts with earlier decisions.
- **Humans authorize, code enforces**: the LLM never authorizes anything. Approvals are hash-bound, tools are
  allowlisted, and every call is audited.
- **Honest by design**: simulated integrations and no-LLM mode are labelled in the UI, the docs and the video. The
  weak held-out injection-detection result is published too.
- **Arabic-first-class**: Arabic and mixed-language analysis, plus a full RTL interface.
- **Free and local**: runs offline with no paid API, and an optional local LLM through Ollama.

## Current demo mode
- **Analysis**: deterministic rule-based analyzer, no LLM. Ollama support is implemented but unverified.
- **Integrations**: simulated HR, Jira and Slack, with every record labelled `simulated`.
- **Data**: SQLite with a fictional company, Nahda Logistics.

## Technology
FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, LangGraph, the MCP Python SDK, SQLite/PostgreSQL · Next.js 15, React 19,
TypeScript, Tailwind CSS 4, Recharts · Playwright and pytest · optional Ollama, sentence-transformers and faster-whisper.
