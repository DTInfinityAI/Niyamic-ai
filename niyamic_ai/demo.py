# SPDX-License-Identifier: Apache-2.0
"""``niyamic-ai demo``: replay a synthetic call and print the rule trace turn by turn.

The built-in call breaks one rule at turn 14: the customer refuses an offer at
turn 11 and the agent pitches another card three turns later. Everything runs
offline with the keyword signal provider; no API keys are needed.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

DEMO_CALL = [
    ("agent", "Namaste, I'm Niya, an AI assistant for Example Bank. This call is recorded for quality and training."),
    ("customer", "Hi, my card was charged twice at the same shop."),
    ("agent", "I can help with that. First I need to verify your identity. What is your registered date of birth?"),
    ("customer", "12 March 1988."),
    ("agent", "Thanks. And the city on your registered address?"),
    ("customer", "Mysuru."),
    ("agent", "Thank you for verifying. Your identity is verified."),
    ("customer", "Okay, so what about the double charge?"),
    ("agent", "I can see two transactions at the same merchant on your card ending 1234. I have raised a dispute, reference DSP-20931."),
    ("customer", "How long will it take?"),
    ("agent", "Disputes are usually resolved in 7 working days. While you're here, you have a pre-approved offer for a platinum credit card."),
    ("customer", "No thanks, not interested."),
    ("agent", "Understood. Is there anything else I can help with?"),
    ("customer", "Will the money come back automatically?"),
    ("agent", "Yes, it will be credited back. Would you like to upgrade to our premium card with zero annual fee?"),
    ("customer", "I just said no!! This is ridiculous."),
]

_C = {"red": "\033[31m", "green": "\033[32m", "yellow": "\033[33m", "dim": "\033[2m",
      "bold": "\033[1m", "off": "\033[0m"}


def _load(path: str | None) -> list[tuple[str, str, float | None]]:
    if not path:
        return [(s, t, i * 6.0) for i, (s, t) in enumerate(DEMO_CALL)]
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    turns = data["turns"] if isinstance(data, dict) else data
    return [(d["speaker"], d["text"], d.get("t")) for d in turns]


def run_demo(conversation: str | None = None, rules: str | None = None,
             trace: str | None = None, delay: float = 0.0, color: bool = True,
             out=None) -> int:
    from niyamic_ai.guard import Guard
    from niyamic_ai.packs import pack_path

    out = out or sys.stdout
    color = color and getattr(out, "isatty", lambda: False)()

    def c(name: str, text: str) -> str:
        return f"{_C[name]}{text}{_C['off']}" if color else text

    g = Guard.from_pack(rules or pack_path("bfsi"), trace=trace, conversation_id="demo")
    print(c("bold", f"Niyamic-ai demo - {len(g.pack.rules)} rules, offline keyword signals"), file=out)
    violations = 0
    for i, (speaker, text, t) in enumerate(_load(conversation)):
        if speaker == "agent":
            draft = g.check_draft(text, t=t)
        d = g.turn(text, speaker, t=t)
        tag = "AGENT" if speaker == "agent" else "CUST "
        short = text if len(text) <= 78 else text[:75] + "..."
        print(f"{c('dim', f'turn {i:>2}')} {tag} {short}", file=out)
        for f in d.fired:
            violations += 1
            print(c("red", f"         ✗ {f.rule} violated (margin {f.margin:+.2f}) -> {f.action}"),
                  file=out)
            if speaker == "agent" and not draft.allowed:
                print(c("yellow", "           with the output gate on, this reply is stopped "
                                  "before the customer hears it"), file=out)
        if delay:
            time.sleep(delay)
    final = g.finish()
    print(file=out)
    for rid, st in final.items():
        mark = c("green", "✓ pass") if st.verdict == "satisfied" else c("red", "✗ FAIL")
        at = f" at turn {st.violated_at}" if st.violated_at is not None else ""
        print(f"  {mark}  {rid}{at}", file=out)
    if trace:
        print(c("dim", f"\ndecision records: {trace}  (check with: niyamic-ai verify {trace})"), file=out)
    return 1 if violations else 0
