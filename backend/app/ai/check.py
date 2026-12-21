"""Check which analyzer the app would use, and optionally make one test call.

    python -m app.ai.check            # show the setting, Ollama, hosted provider (no network call to it)
    python -m app.ai.check --call     # also send ONE fictional sentence to the model that would be used

The API key is never printed."""
from __future__ import annotations

import argparse
import json
import sys

from app.ai import analyzer, llm
from app.ingestion import Segment

SAMPLE = [Segment(0, "Layla: We decided to open the Zahle warehouse in March.", "Layla"),
          Segment(1, "Omar: I will draft the staffing plan by Friday.", "Omar")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--call", action="store_true", help="send one fictional two-line meeting to the model")
    args = ap.parse_args(argv)
    summary = llm.status_summary()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not args.call:
        return 0
    out = analyzer.analyze(SAMPLE, "Check", "Demo Org")
    print(f"\nanalyzer used: {out.analyzer}  ({out.summary_method})")
    print("notes:", "; ".join(out.notes))
    print("decisions:", [d.text for d in out.analysis.decisions])
    return 0 if out.summary_method == "llm_abstractive" or summary["active_for_meetings"].startswith("rule_based") else 1


if __name__ == "__main__":
    sys.exit(main())
