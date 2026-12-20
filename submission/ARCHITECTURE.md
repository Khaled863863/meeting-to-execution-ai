# Architecture

```mermaid
flowchart LR
  IN[Meeting input<br/>record · upload · paste] --> AN[AI analysis<br/>router: local LLM, else deterministic analyzer]
  AN --> MEM[Organizational memory & RAG<br/>permission-filtered, cited]
  MEM --> PLAN[Project & task generation<br/>dependencies · timeline validation]
  PLAN --> ASG[Employee assignment<br/>skills · workload · reasons]
  ASG --> APR{{Human approval<br/>hash-bound, expiring}}
  APR --> GW[Tool gateway<br/>allowlist · RBAC · schema · idempotency · audit]
  MCP[MCP server] --> GW
  GW --> HR[HR · read-only]
  GW --> JI[Jira]
  GW --> SL[Slack]
  GW --> FU[Execution & follow-up<br/>reminders · escalation · reports]
```

## Implementation status
| Component | Status | Notes |
|---|---|---|
| Meeting input: text, file upload, chunked live recording | Working | Audio is stored. Transcription needs the optional faster-whisper package, which isn't installed in the demo. |
| Meeting analysis | Working (deterministic analyzer) | The local LLM (Ollama) path is tested against a fake server, but **unverified** with a real model: no LLM ran in the demo. |
| Organizational memory and RAG | Working | Hashing embeddings in the demo. Optional sentence-transformers. |
| Project and task generation, dependency and timeline checks | Working | |
| Employee assignment with explanations | Working | |
| Human approval | Working | Hash-bound, expiring, supersede-on-edit |
| LangGraph pipeline (14 persisted stages, retry-from-stage) | Working | |
| Tool gateway | Working | |
| MCP server (stdio) | Working | Smoke-tested with an MCP client |
| HR, Jira and Slack adapters | **Simulated** in the demo | Connected adapters exist but are **unverified** against real services |
| Follow-up scheduler | Working | Reminders are delivered through simulated Slack |
| System prompts | Partial | Versioned prompt files. Only used when an LLM is configured. |
| RBAC and confidentiality | Working | |
| OAuth | **Not implemented** | Session login. Connectors use API tokens from environment variables. |
| Guardrails | Working | Schema validation, allowlists, approval binding, layered injection scanning (weak on unseen attacks: held-out 2/8) |
| Semantic cache | Working | Scoped per user permission |
| Intelligent routing | Partial | Small/large model routing with deterministic fallback. Only the fallback has been verified. |
| Observability | Working | Agent events, audit log, security events, metrics |
| Evaluations | Working | Small synthetic set |
| Docker Compose / PostgreSQL | **Unverified** | The verified path is native SQLite |

More detail: [`../ARCHITECTURE.md`](../ARCHITECTURE.md) (pipeline, trust boundaries) and [`../docs/database.md`](../docs/database.md).
