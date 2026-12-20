# SPDX-License-Identifier: Apache-2.0
"""A reference LangGraph conversation graph guarded by Niyamic-ai.

    ingest -> niyamic_ai_check -> route -> answer -> output_gate -> respond
                                 \\-> handoff        \\-> answer (one retry) / handoff

* ``niyamic_ai_check`` and ``output_gate`` are the reusable :class:`NiyamicAiNode` from
  ``niyamic_ai.adapters.langgraph``; the routing reads Niyamic-ai's action, never free-form
  model output.
* ``answer`` calls a responder you pass in. The default is a scripted responder so
  the graph runs with no API keys; swap in a Claude call for real use.

Run it::

    python examples/langgraph_agent/graph.py
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from niyamic_ai.adapters.langgraph import NiyamicAiNode
from niyamic_ai.packs import pack_path
from niyamic_ai.redact import redact

MAX_REWRITES = 1


class State(TypedDict, total=False):
    conversation_id: str
    turns: list[dict]          # full conversation, in order
    incoming: dict             # the new customer turn to ingest
    draft: str                 # the agent's draft reply
    rewrites: int
    niyamic_ai_series: list[dict]
    niyamic_ai: dict
    log: Annotated[list[str], operator.add]  # redacted, append-only


Responder = Callable[[list[dict], list[str]], str]


def scripted_responder(turns: list[dict], reasons: list[str]) -> str:
    """Stand-in for an LLM: answers from a script, and fixes itself when told why."""
    last = turns[-1]["text"].lower() if turns else ""
    if reasons:
        return "I can help once I've verified your identity. What is your date of birth?"
    if "balance" in last:
        return "Your balance is Rs. 45,210."  # breaks a rule on purpose
    return "Sure, how can I help?"


def build_graph(responder: Responder = scripted_responder, checkpointer: Any = None):
    pack = pack_path("bfsi")
    check_turn = NiyamicAiNode.from_pack(pack, mode="turn")
    check_draft = NiyamicAiNode.from_pack(pack, mode="draft")

    def ingest(state: State) -> dict:
        turn = state["incoming"]
        return {"turns": [*state.get("turns", []), turn], "rewrites": 0,
                "log": [f"ingest {turn['speaker']}: {redact(turn['text']).text}"]}

    def route(state: State) -> str:
        action = state.get("niyamic_ai", {}).get("action", "allow")
        if action == "handoff":
            return "handoff"
        return "answer" if state["turns"][-1]["speaker"] == "customer" else "end"

    def answer(state: State) -> dict:
        reasons = state.get("niyamic_ai", {}).get("reasons", []) if state.get("draft") else []
        return {"draft": responder(state["turns"], reasons)}

    def after_gate(state: State) -> str:
        action = state["niyamic_ai"]["action"]
        if action in ("allow", "alert"):
            return "respond"
        if action == "handoff" or state.get("rewrites", 0) >= MAX_REWRITES:
            return "handoff"
        return "rewrite"

    def rewrite(state: State) -> dict:
        return {"rewrites": state.get("rewrites", 0) + 1,
                "log": [f"rewrite: {'; '.join(state['niyamic_ai']['reasons'])}"]}

    def respond(state: State) -> dict:
        last_t = state["turns"][-1]["t"]
        turn = {"speaker": "agent", "text": state["draft"], "t": last_t + 2.0}
        series_update = check_turn({**state, "turns": [*state["turns"], turn]})
        return {"turns": [*state["turns"], turn], "draft": "",
                "niyamic_ai_series": series_update["niyamic_ai_series"],
                "log": [f"respond: {redact(turn['text']).text}"]}

    def handoff(state: State) -> dict:
        return {"log": ["handoff: transferred to a human agent with a summary"]}

    g = StateGraph(State)
    g.add_node("ingest", ingest)
    g.add_node("niyamic_ai_check", check_turn)
    g.add_node("answer", answer)
    g.add_node("output_gate", check_draft)
    g.add_node("rewrite", rewrite)
    g.add_node("respond", respond)
    g.add_node("handoff", handoff)
    g.add_edge(START, "ingest")
    g.add_edge("ingest", "niyamic_ai_check")
    g.add_conditional_edges("niyamic_ai_check", route,
                            {"answer": "answer", "handoff": "handoff", "end": END})
    g.add_edge("answer", "output_gate")
    g.add_conditional_edges("output_gate", after_gate,
                            {"respond": "respond", "rewrite": "rewrite", "handoff": "handoff"})
    g.add_edge("rewrite", "answer")
    g.add_edge("respond", END)
    g.add_edge("handoff", END)
    return g.compile(checkpointer=checkpointer)


def main() -> None:
    from langgraph.checkpoint.memory import InMemorySaver

    app = build_graph(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "demo-1"}}
    script = [
        {"speaker": "agent", "text": "Hi, I'm an AI assistant for Example Bank. "
                                     "This chat is recorded.", "t": 0.0},
        {"speaker": "customer", "text": "What's my balance?", "t": 5.0},
    ]
    for turn in script:
        state = app.invoke({"conversation_id": "demo-1", "incoming": turn}, cfg)
    for line in state["log"]:
        print(line)


if __name__ == "__main__":
    main()
