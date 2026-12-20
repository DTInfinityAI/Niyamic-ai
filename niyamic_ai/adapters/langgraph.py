# SPDX-License-Identifier: Apache-2.0
"""A reusable LangGraph node that runs Niyamic-ai on each turn and on each draft reply.

The node is a pure function of graph state: the signal series lives in state (so a
checkpointer persists it) and the monitor is rebuilt from it on every call, which
costs microseconds per turn for conversation-length traces.

State keys (names are configurable):

* ``turns``          list of ``{"speaker", "text", "t"}``; the last one is checked in
                     ``mode="turn"``
* ``draft``          the draft agent reply checked in ``mode="draft"``
* ``niyamic_ai_series``   list of ``{"signals", "t"}``, appended in ``mode="turn"``
* ``niyamic_ai``          the latest decision (redacted payload) written by the node

::

    from langgraph.graph import StateGraph
    from niyamic_ai.adapters.langgraph import NiyamicAiNode

    check_turn = NiyamicAiNode.from_pack(pack_path("bfsi"), mode="turn")
    check_draft = NiyamicAiNode.from_pack(pack_path("bfsi"), mode="draft")
    graph.add_node("niyamic_ai_check", check_turn)
    graph.add_node("output_gate", check_draft)
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from niyamic_ai.exporters.base import decision_payload
from niyamic_ai.guard import Decision, Guard
from niyamic_ai.rules import RulePack, load_pack
from niyamic_ai.signals import KeywordProvider, SignalProvider, Turn, load_catalogue
from niyamic_ai.trace import TraceWriter


class NiyamicAiNode:
    def __init__(
        self,
        pack: RulePack,
        provider_factory: Callable[[], SignalProvider],
        mode: str = "turn",
        trace: TraceWriter | None = None,
        turns_key: str = "turns",
        draft_key: str = "draft",
        series_key: str = "niyamic_ai_series",
        out_key: str = "niyamic_ai",
        conversation_key: str = "conversation_id",
        on_decision: Callable[[Decision, str], None] | None = None,
    ) -> None:
        if mode not in ("turn", "draft"):
            raise ValueError("mode must be 'turn' or 'draft'")
        self.pack = pack
        self.provider_factory = provider_factory
        self.mode = mode
        self.trace = trace
        self.keys = dict(turns=turns_key, draft=draft_key, series=series_key, out=out_key,
                         conv=conversation_key)
        self.on_decision = on_decision

    @classmethod
    def from_pack(cls, rules: str | Path, catalogue: str = "bfsi", **kw) -> NiyamicAiNode:
        cat = load_catalogue(catalogue)
        return cls(load_pack(rules), lambda: KeywordProvider(cat), **kw)

    def __call__(self, state: Mapping[str, Any]) -> dict[str, Any]:
        k = self.keys
        turns = [_turn(t) for t in state.get(k["turns"], [])]
        series = list(state.get(k["series"], []))
        conv = str(state.get(k["conv"], "") or "conversation")
        guard = Guard(self.pack, self.provider_factory(), self.trace, conversation_id=conv)
        if self.mode == "turn":
            if not turns:
                raise ValueError(f"state[{k['turns']!r}] is empty")
            guard.restore(series, turns[:-1])
            d = guard.turn(turns[-1])
            series.append({"signals": d.signals, "t": turns[-1].t})
            update: dict[str, Any] = {k["series"]: series}
        else:
            draft = state.get(k["draft"])
            if not draft:
                raise ValueError(f"state[{k['draft']!r}] is empty")
            guard.restore(series, turns)
            last_t = turns[-1].t if turns else 0.0
            dt = _turn(draft, "agent", last_t) if isinstance(draft, Mapping) else \
                Turn("agent", str(draft), last_t)
            d = guard.check_draft(dt)
            update = {}
        if self.on_decision:
            self.on_decision(d, conv)
        update[k["out"]] = decision_payload(d, conv) | {"reasons": d.reasons,
                                                        "explain": d.explain()}
        return update


def _turn(t: Any, speaker: str = "customer", default_t: float = 0.0) -> Turn:
    if isinstance(t, Turn):
        return t
    if isinstance(t, Mapping):
        return Turn(str(t.get("speaker", speaker)), str(t["text"]),
                    float(t.get("t", default_t)))
    raise TypeError(f"cannot read a turn from {type(t).__name__}")


def route_on_action(state: Mapping[str, Any], out_key: str = "niyamic_ai") -> str:
    """Conditional-edge helper: returns the decision's action
    (``allow``/``alert``/``rewrite``/``block``/``handoff``)."""
    return str((state.get(out_key) or {}).get("action", "allow"))
