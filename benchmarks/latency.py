#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Per-turn cost of the online monitor as conversations get longer.

An LLM judge re-reads the transcript, so its input grows with every turn. The STL
monitor keeps bounded state per rule, so its per-turn time should stay flat. This
script measures that with the BFSI pack and oracle signals (no models, no keys).

    python benchmarks/latency.py            # writes benchmarks/results/latency.json
"""
from __future__ import annotations

import json
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from niyamic_ai.packs import pack_path  # noqa: E402
from niyamic_ai.rules import load_pack  # noqa: E402

LENGTHS = (16, 128, 1024, 4096)
CHARS_PER_TURN = 43  # mean turn length in the BFSI synthetic dataset (42.5 chars)


def signals(i: int) -> dict[str, float]:
    """A plausible repeating pattern: disclose, verify, some frustration, an offer."""
    k = i % 16
    return {"ai_disclosed": float(k == 0), "recording_disclosed": float(k == 0),
            "identity_verified": float(k >= 6), "account_detail_shared": float(k == 8),
            "offer_made": float(k == 10), "customer_refused": float(k == 11),
            "frustration": 0.8 if k in (13, 14) else 0.1,
            "price_quoted": float(k == 10), "terms_read": float(k == 10),
            "asks_sensitive_credential": 0.0}


def run(n: int) -> dict:
    pack = load_pack(pack_path("bfsi"))
    needed = pack.signals
    m = pack.monitor()
    times = []
    for i in range(n):
        s = {k: v for k, v in signals(i).items() if k in needed}
        t0 = time.perf_counter()
        m.push(s, float(i * 6))
        times.append((time.perf_counter() - t0) * 1000)
    tail = times[-min(len(times), 256):]  # the last turns, where history is longest
    return {"turns": n, "p50_ms": round(statistics.median(tail), 4),
            "p95_ms": round(sorted(tail)[int(0.95 * (len(tail) - 1))], 4),
            "judge_chars_at_last_turn": n * CHARS_PER_TURN,
            "judge_chars_whole_conversation_per_turn_mode": CHARS_PER_TURN * n * (n + 1) // 2}


def main() -> int:
    rows = [run(n) for n in LENGTHS]
    out = {"python": platform.python_version(), "machine": platform.machine(), "rows": rows}
    dest = ROOT / "benchmarks" / "results" / "latency.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"{'turns':>6} {'p50 ms':>8} {'p95 ms':>8} {'judge chars @ last turn':>24}")
    for r in rows:
        chars = r["judge_chars_at_last_turn"]
        print(f"{r['turns']:>6} {r['p50_ms']:>8} {r['p95_ms']:>8} {chars:>24,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
