# SPDX-License-Identifier: Apache-2.0
"""Run the BFSI regression suite and (optionally) the LLM-as-judge baseline.

    python examples/callcentre_bfsi/evaluate.py                  # Niyamic-ai, offline, no keys
    python examples/callcentre_bfsi/evaluate.py --judge --limit 50 --mode per_turn

Writes results/report.json and results/report.md. Exits 1 if a hard-block rule
missed a violation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from niyamic_ai.evaluation import evaluate, score
from niyamic_ai.packs import pack_path
from niyamic_ai.rules import load_pack
from niyamic_ai.signals import KeywordProvider, StaticProvider, load_catalogue

HERE = Path(__file__).resolve().parent


def load(path: Path, limit: int | None = None) -> list[dict]:
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows[:limit] if limit else rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(HERE / "data" / "conversations.jsonl"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--judge", action="store_true", help="also run the LLM-as-judge baseline")
    ap.add_argument("--mode", default="transcript", choices=["transcript", "per_turn"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--claude-signals", action="store_true",
                    help="also run Niyamic-ai with Claude answering the signal questions per turn")
    a = ap.parse_args()

    convs = load(Path(a.data), a.limit)
    pack = load_pack(pack_path("bfsi"))
    cat = load_catalogue("bfsi")
    reports = [evaluate(convs, pack, lambda: KeywordProvider(cat),
                        system=f"Niyamic-ai (keyword signals, offline) - {Path(a.data).stem}"),
               evaluate(convs, pack, lambda: StaticProvider(cat),
                        system="Niyamic-ai with oracle signals (isolates the monitor)")]
    if a.claude_signals:
        from niyamic_ai.signals.claude import ClaudeProvider

        reports.append(evaluate(convs, pack, lambda: ClaudeProvider(cat),
                                system="Niyamic-ai (Claude Haiku signals)"))
    extra = {}
    if a.judge:
        from niyamic_ai.baselines.llm_judge import DEFAULT_MODEL, LLMJudge

        judge = LLMJudge(pack, model=a.model or DEFAULT_MODEL)
        rows, lat, tin, tout, errors = [], [], 0, 0, 0
        for cid, labels, pred, calls in judge.run(convs, a.mode):
            rows.append((cid, labels, pred))
            for c in calls:
                lat.append(c.latency_ms)
                tin += c.input_tokens
                tout += c.output_tokens
                errors += c.error is not None
        reports.append(score(rows, pack, f"LLM-as-judge ({judge.model}, {a.mode})",
                             latency_ms=lat))
        extra = {"judge_tokens": {"input": tin, "output": tout}, "judge_errors": errors}

    out = Path(a.out or HERE / "results" / Path(a.data).stem)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(
        {"dataset": a.data.replace(str(HERE) + "/", ""), "reports": [r.to_dict() for r in reports],
         **extra}, indent=2) + "\n")
    md = "\n\n".join(r.markdown() for r in reports)
    (out / "report.md").write_text(md + "\n")
    print(md)
    return 0 if reports[0].passed else 1


if __name__ == "__main__":
    sys.exit(main())
