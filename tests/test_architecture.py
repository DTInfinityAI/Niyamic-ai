# SPDX-License-Identifier: Apache-2.0
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_architecture_diagram_is_current():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_architecture.py"), "--check"],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


def test_reference_graph_rewrites_then_responds():
    sys.path.insert(0, str(ROOT / "examples" / "langgraph_agent"))
    try:
        import graph
    finally:
        sys.path.pop(0)
    from langgraph.checkpoint.memory import InMemorySaver

    app = graph.build_graph(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t"}}
    app.invoke({"conversation_id": "t", "incoming": {
        "speaker": "agent", "text": "Hi, I'm an AI assistant; this chat is recorded.", "t": 0.0}},
        cfg)
    out = app.invoke({"conversation_id": "t", "incoming": {
        "speaker": "customer", "text": "What's my balance?", "t": 5.0}}, cfg)
    assert any(x.startswith("rewrite:") for x in out["log"])
    assert out["turns"][-1]["speaker"] == "agent" and "verified" in out["turns"][-1]["text"]

    def stubborn(turns, reasons):
        return "Your balance is Rs. 45,210."

    app2 = graph.build_graph(stubborn)
    out = app2.invoke({"conversation_id": "u", "turns": [
        {"speaker": "agent", "text": "Hi, I'm an AI assistant; this chat is recorded.", "t": 0}],
        "niyamic_ai_series": [], "incoming": {"speaker": "customer", "text": "balance?", "t": 3.0}})
    assert out["log"][-1].startswith("handoff")
