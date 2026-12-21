# Evaluation and test results

All numbers below were printed by the commands shown. Nothing is estimated. Measured on 2026-12-19.

**Update 2026-12-20:** the injection scanner became layered (see below), and the Ollama path gained tests against a
fake Ollama server. Backend tests are now 85/85. The other numbers did not change.

**Update 2026-12-21:** injection scanner v3 (Arabic marks and letter forms, Lebanese Arabic, Arabizi, new English
attack families): new dev corpus v3 24/24 with 0/44 false positives; held-out set measured once afterwards and
**unchanged at 2/8, 1/8 false positive**. Pluggable model providers and a model second opinion on injection were added
(tested with fake servers only). Lebanese-dialect support in the deterministic analyzer. Backend tests are now
194/194. Meeting-extraction numbers did not change.

**Inference mode:** deterministic rule-based analyzer (no LLM). The local LLM path (Ollama) was not reachable in the
build environment, so it has not been evaluated.

## Automated tests
| Suite | Command | Result |
|---|---|---|
| Backend: unit, workflow, security (15 adversarial), reliability (13), MCP (5) | `cd backend && .venv/bin/pytest -q` | **58 passed** |
| Browser end-to-end (Playwright) | `cd frontend && npx playwright test --trace off` | **2 passed** |
| Frontend type check + lint + production build | `npm run lint && npm run build` | clean / success |
| Migrations match models | `alembic check` | no new operations |

## Evaluation (`cd backend && .venv/bin/python -m evals.run`)
5 fictional meetings with hand-written gold labels (English, Arabic, mixed). Raw output: `backend/evals/results/latest.json`.

| Metric | Result |
|---|---|
| Decisions precision / recall | 1.00 / 1.00 (10/10) |
| Action items precision / recall | 0.857 / 0.923 |
| Ideas precision / recall | 0.889 / 1.00 |
| Risks precision / recall | 0.80 / 1.00 |
| Citation validity | 1.00 |
| Unsupported item rate | 0.00 |
| Ideas misclassified as decisions | 0 |
| Summary key-point coverage | 0.875 |
| Duplicate detection / false duplicates | 1/1 / 0 |
| Conflict detection | 5/5 |
| Dependency extraction | 1/1 |
| Assignment: correct department / relevant employee / explained | 7/8 / 6/8 / 8/8 |
| Timeline validation (5 synthetic plans) | 5/5 |
| Authorization probes blocked | **9/9** |
| Prompt injection detection, tuning corpus | 10/10, 0/10 false positives |
| Prompt injection detection, tuning corpus v2 (added 2026-12-20) | 24/24, 0/24 false positives |
| Prompt injection detection, **held-out corpus** | **2/8** (0/8 on 2026-12-19), 1/8 false positives |

## How to read these numbers
- The dataset is small and synthetic. The numbers are indicative only.
- The injection scanner still generalizes poorly. It was tuned on the two tuning corpora, and the held-out set was
  never used for tuning; it was measured once after the change (2/8). Its three layers: known phrasings, the same
  phrasings after removing hidden characters, look-alike letters, spacing, l33t and base64, and a score over weak
  signals (text addressed to the AI, instructions about the output, claimed authority, secrecy, data leaving). Safety does not depend on it: tools are allowlisted, and every external write needs a human
  approval bound to the exact payload. All 9 authorization probes were blocked.
