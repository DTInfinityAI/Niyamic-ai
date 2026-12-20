# SPDX-License-Identifier: Apache-2.0
"""Run a rule pack over a live conversation: signals -> monitor -> actions -> trace.

>>> from niyamic_ai.guard import Guard
>>> g = Guard.from_pack("examples/callcentre_bfsi/rules")          # doctest: +SKIP
>>> d = g.check_draft("Please share the OTP you just received.")  # doctest: +SKIP
>>> d.action                                                       # doctest: +SKIP
'block'

A :class:`Guard` holds one conversation. ``turn`` commits a turn (customer or agent);
``check_draft`` scores a draft agent reply without committing it, so the reply can
be blocked or rewritten before anyone hears it. Every call appends a decision record
when a trace writer is attached.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from niyamic_ai.core.monitor import OnlineMonitor, RuleState
from niyamic_ai.redact import Redactor
from niyamic_ai.rules import RulePack, load_pack
from niyamic_ai.signals import KeywordProvider, SignalProvider, Turn, load_catalogue
from niyamic_ai.trace import TraceWriter

# When several rules fire on the same turn, the strongest action wins.
ACTION_ORDER = {"handoff": 4, "block": 3, "rewrite": 2, "alert": 1, "allow": 0}


@dataclass
class Fired:
    rule: str
    action: str
    severity: str
    hard_block: bool
    remedy: str
    margin: float | None

    def to_dict(self) -> dict:
        return {
            "rule": self.rule, "action": self.action, "severity": self.severity,
            "hard_block": self.hard_block, "remedy": self.remedy, "margin": self.margin,
        }


@dataclass
class Decision:
    """What Niyamic-ai decided about one turn or draft."""

    kind: str  # "turn" or "draft"
    turn_index: int
    signals: dict[str, float]
    states: dict[str, RuleState]
    fired: list[Fired]
    latency_ms: dict[str, float] = field(default_factory=dict)
    record_hash: str | None = None

    @property
    def action(self) -> str:
        """The strongest action of the rules that fired on this turn, or ``"allow"``."""
        if not self.fired:
            return "allow"
        return max((f.action for f in self.fired), key=ACTION_ORDER.__getitem__)

    @property
    def allowed(self) -> bool:
        return self.action in ("allow", "alert")

    @property
    def reasons(self) -> list[str]:
        return [f"{f.rule}: {f.remedy}" if f.remedy else f.rule for f in self.fired]

    def explain(self) -> str:
        """A plain-language 'why did the bot do this?' line."""
        if not self.fired:
            return "No rule was broken; the reply was allowed."
        parts = [f"Rule '{f.rule}' ({f.severity}) would be broken, so Niyamic-ai chose to "
                 f"{f.action}." + (f" {f.remedy}" if f.remedy else "") for f in self.fired]
        return " ".join(parts)


class Guard:
    def __init__(
        self,
        pack: RulePack,
        provider: SignalProvider,
        trace: TraceWriter | None = None,
        conversation_id: str | None = None,
        agent_version: str = "",
        redactor: Redactor | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.pack = pack
        self.provider = provider
        self.trace = trace
        self.conversation_id = conversation_id or uuid.uuid4().hex
        self.agent_version = agent_version
        self.redactor = redactor or Redactor()
        self.monitor: OnlineMonitor = pack.monitor()
        self.history: list[Turn] = []
        self._clock = clock
        self._t0: float | None = None
        provider.reset()

    @classmethod
    def from_pack(cls, rules: str | Path, catalogue: str | Path = "bfsi",
                  trace: str | Path | None = None, **kw) -> Guard:
        """A guard with the offline keyword provider (no network, no keys)."""
        pack = load_pack(rules)
        provider = KeywordProvider(load_catalogue(catalogue))
        writer = TraceWriter(trace) if trace else None
        return cls(pack, provider, writer, **kw)

    @classmethod
    def quick(cls, rules, signals, **kw) -> Guard:
        """A guard from :func:`niyamic_ai.rule` rules and a signal function (no keys)."""
        from niyamic_ai.quick import quick_guard

        return quick_guard(rules, signals, **kw)

    # ----- public API -------------------------------------------------------------

    def reset(self, conversation_id: str | None = None) -> None:
        """Start a new conversation with the same rules and provider."""
        self.monitor = self.pack.monitor()
        self.provider.reset()
        self.history = []
        self._t0 = None
        self.conversation_id = conversation_id or uuid.uuid4().hex

    def restore(self, series: Sequence[Mapping], history: Sequence[Turn] = ()) -> None:
        """Rebuild state from a recorded signal series ``[{"signals": {...}, "t": s}]``
        without writing records. Lets stateless callers keep state in their own store."""
        self.monitor = self.pack.monitor()
        self.provider.reset()
        for item in series:
            self.monitor.push(item["signals"], item.get("t"))
        if series:
            self.provider.restore(series[-1]["signals"])
            self._t0 = None
        self.history = list(history)

    def turn(self, text: str | Turn, speaker: str = "customer", t: float | None = None,
             tool_calls: Sequence[Mapping] = ()) -> Decision:
        """Commit a turn and return the decision."""
        turn = self._as_turn(text, speaker, t)
        return self._decide("turn", turn, tool_calls)

    def check_draft(self, text: str | Turn, t: float | None = None,
                    tool_calls: Sequence[Mapping] = ()) -> Decision:
        """Score a draft agent reply without committing it."""
        turn = self._as_turn(text, "agent", t)
        return self._decide("draft", turn, tool_calls)

    def finish(self) -> dict[str, RuleState]:
        states = self.monitor.finish()
        if self.trace:
            self.trace.append("finish", {
                "conversation_id": self.conversation_id,
                "verdicts": [s.to_dict() for s in states.values()],
            }, ts=_now())
        return states

    # ----- internals --------------------------------------------------------------

    def _as_turn(self, text: str | Turn, speaker: str, t: float | None) -> Turn:
        if isinstance(text, Turn):
            return text
        if t is None:
            # Wall-clock time since the previous turn, added to that turn's timestamp,
            # so timestamps never go backwards when callers mix explicit and clock time.
            now = self._clock()
            last_t = self.monitor.times[-1] if self.monitor.times else 0.0
            t = last_t if self._t0 is None else last_t + max(0.0, now - self._t0)
            self._t0 = now
        return Turn(speaker, text, t)

    def _decide(self, kind: str, turn: Turn, tool_calls: Sequence[Mapping]) -> Decision:
        t0 = time.perf_counter()
        fn = self.provider.signals if kind == "turn" else self.provider.peek
        res = fn(turn, self.history, self.pack.signals)
        t1 = time.perf_counter()
        before = self.monitor.state() if self.monitor.n else {}
        mon = self.monitor.push if kind == "turn" else self.monitor.peek
        states = mon(res.values, turn.t)
        t2 = time.perf_counter()
        index = self.monitor.n - 1 if kind == "turn" else self.monitor.n
        fired = []
        for c in self.pack.rules:
            st = states[c.rule.id]
            was = before.get(c.rule.id)
            if st.verdict == "violated" and (was is None or was.verdict != "violated"):
                fired.append(Fired(c.rule.id, c.rule.action, c.rule.severity,
                                   c.rule.hard_block, c.rule.remedy, st.margin))
        if kind == "turn":
            self.history.append(turn)
        d = Decision(kind, index, res.values, states, fired,
                     {"signals": (t1 - t0) * 1000, "niyamic_ai_check": (t2 - t1) * 1000})
        if self.trace:
            rec = self.trace.append(kind, {
                "conversation_id": self.conversation_id,
                "turn_index": index,
                "t": turn.t,
                "speaker": turn.speaker,
                "text_redacted": self.redactor.redact(turn.text).text,
                "signals": res.values,
                "verdicts": [s.to_dict() for s in states.values()],
                "fired": [f.to_dict() for f in fired],
                "action": d.action,
                "model": res.model.to_dict(),
                "prompt_version": res.prompt_version,
                "rule_pack": {"name": self.pack.name, "digest": self.pack.digest},
                "agent_version": self.agent_version,
                "tool_calls": [_redact_tool(self.redactor, tc) for tc in tool_calls],
                "latency_ms": d.latency_ms,
            }, ts=_now())
            d.record_hash = rec["hash"]
        return d


def _redact_tool(r: Redactor, tc: Mapping) -> dict:
    from niyamic_ai.redact import redact_obj

    return redact_obj(dict(tc), r)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
