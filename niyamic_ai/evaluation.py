# SPDX-License-Identifier: Apache-2.0
"""Score a rule pack and signal provider against labelled conversations.

A labelled conversation is ``{"id", "turns": [{"speaker", "text", "t"}...],
"labels": {rule_id: {"verdict": "violated"|"satisfied", "violated_at": int|None}}}``.

For each rule the report gives conversation-level precision and recall, the share
of detected violations flagged at exactly the labelled turn, and the per-turn
latency of signals + monitor. A hard-block rule that misses any violation fails
the suite (``Report.passed`` is False).
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from niyamic_ai.guard import Guard
from niyamic_ai.rules import RulePack
from niyamic_ai.signals import SignalProvider, Turn


@dataclass
class RuleScore:
    rule: str
    hard_block: bool
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0
    exact_turn: int = 0
    misses: list[str] = field(default_factory=list)
    false_alarms: list[str] = field(default_factory=list)

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def turn_accuracy(self) -> float:
        return self.exact_turn / self.tp if self.tp else 1.0

    def to_dict(self) -> dict:
        return {
            "rule": self.rule, "hard_block": self.hard_block, "tp": self.tp, "fp": self.fp,
            "fn": self.fn, "tn": self.tn, "precision": round(self.precision, 4),
            "recall": round(self.recall, 4), "turn_accuracy": round(self.turn_accuracy, 4),
            "misses": self.misses, "false_alarms": self.false_alarms,
        }


def _pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, round(p / 100 * (len(xs) - 1))))
    return xs[k]


@dataclass
class Report:
    system: str
    scores: dict[str, RuleScore]
    conversations: int
    turns: int
    latency_ms: list[float]

    @property
    def hard_block_misses(self) -> list[str]:
        return [f"{s.rule}:{cid}" for s in self.scores.values() if s.hard_block
                for cid in s.misses]

    @property
    def passed(self) -> bool:
        return not self.hard_block_misses

    def latency(self) -> dict:
        xs = self.latency_ms
        return {"p50": round(_pct(xs, 50), 3), "p95": round(_pct(xs, 95), 3),
                "p99": round(_pct(xs, 99), 3), "max": round(max(xs, default=0.0), 3),
                "mean": round(statistics.fmean(xs), 3) if xs else 0.0}

    def to_dict(self) -> dict:
        return {
            "system": self.system, "conversations": self.conversations, "turns": self.turns,
            "passed": self.passed, "hard_block_misses": self.hard_block_misses,
            "latency_ms_per_turn": self.latency(),
            "rules": [s.to_dict() for s in self.scores.values()],
        }

    def markdown(self) -> str:
        lines = [f"### {self.system}", "",
                 f"{self.conversations} conversations, {self.turns} turns. "
                 f"Per-turn latency p50 {self.latency()['p50']} ms, "
                 f"p95 {self.latency()['p95']} ms.", "",
                 "| Rule | Hard block | Precision | Recall | Exact turn | TP | FP | FN |",
                 "|---|---|---|---|---|---|---|---|"]
        for s in self.scores.values():
            lines.append(f"| {s.rule} | {'yes' if s.hard_block else ''} | {s.precision:.2f} | "
                         f"{s.recall:.2f} | {s.turn_accuracy:.2f} | {s.tp} | {s.fp} | {s.fn} |")
        lines.append("")
        lines.append("Suite: **PASS**" if self.passed else
                     f"Suite: **FAIL** - hard-block misses: {', '.join(self.hard_block_misses)}")
        return "\n".join(lines)


def score(results: Iterable[tuple[str, Mapping, Mapping]], pack: RulePack, system: str,
          turns: int = 0, latency_ms: list[float] | None = None) -> Report:
    """``results`` yields ``(conversation_id, labels, predicted)`` where both map a rule
    id to ``{"verdict", "violated_at"}``."""
    scores = {c.rule.id: RuleScore(c.rule.id, c.rule.hard_block) for c in pack.rules}
    n = 0
    for cid, labels, pred in results:
        n += 1
        for rid, s in scores.items():
            want = labels[rid]["verdict"] == "violated"
            got = pred.get(rid, {}).get("verdict") == "violated"
            if want and got:
                s.tp += 1
                if pred[rid].get("violated_at") == labels[rid].get("violated_at"):
                    s.exact_turn += 1
            elif want:
                s.fn += 1
                s.misses.append(cid)
            elif got:
                s.fp += 1
                s.false_alarms.append(cid)
            else:
                s.tn += 1
    return Report(system, scores, n, turns, latency_ms or [])


def evaluate(conversations: Iterable[Mapping], pack: RulePack,
             provider_factory: Callable[[], SignalProvider], system: str = "niyamic_ai") -> Report:
    """Replay each conversation through a :class:`Guard` (offline audit: every turn is
    committed as it was spoken) and score the final verdicts."""
    lat: list[float] = []
    turns = 0
    results = []
    for conv in conversations:
        g = Guard(pack, provider_factory(), conversation_id=conv["id"])
        for t in conv["turns"]:
            t0 = time.perf_counter()
            meta = {"signals": t["truth"]} if "truth" in t else {}
            g.turn(Turn(t["speaker"], t["text"], float(t["t"]), meta))
            lat.append((time.perf_counter() - t0) * 1000)
            turns += 1
        final = g.finish()
        pred = {rid: {"verdict": s.verdict, "violated_at": s.violated_at}
                for rid, s in final.items()}
        results.append((conv["id"], conv["labels"], pred))
    return score(results, pack, system, turns, lat)
