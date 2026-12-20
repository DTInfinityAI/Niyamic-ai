# SPDX-License-Identifier: Apache-2.0
import asyncio
import io
import json

import pytest

from niyam.adapters.claude_agent_sdk import NiyamHooks
from niyam.adapters.langgraph import NiyamNode, route_on_action
from niyam.exporters import JsonExporter, LangfuseExporter, OTelExporter, decision_payload
from niyam.guard import Guard
from niyam.packs import pack_path
from niyam.trace import verify_trace

GREETING = "Hello, I'm an AI assistant from Example Bank. This call is recorded."


def guard(**kw):
    return Guard.from_pack(pack_path("bfsi"), conversation_id="c1", **kw)


def test_guard_blocks_and_explains(tmp_path):
    g = guard(trace=tmp_path / "t.jsonl", agent_version="v1")
    assert g.turn(GREETING, "agent", t=0).action == "allow"
    g.turn("What is my balance? my number is 9876543210", "customer", t=3)
    d = g.check_draft("Your balance is Rs. 45,000", t=5)
    assert d.action == "block" and not d.allowed and "identity" in d.explain()
    assert d.fired[0].hard_block
    d2 = g.check_draft("Sure, let me verify your identity first.", t=5)
    assert d2.allowed and d2.explain().startswith("No rule")
    g.turn("Sure, let me verify your identity first.", "agent", t=5)
    states = g.finish()
    assert states["identity_before_account_details"].verdict == "satisfied"
    res = verify_trace(tmp_path / "t.jsonl")
    assert res.ok and res.count == 6
    rec = [json.loads(x) for x in (tmp_path / "t.jsonl").read_text().splitlines()][1]
    assert "[PHONE]" in rec["data"]["text_redacted"]
    assert rec["data"]["model"]["licence"] == "Apache-2.0"
    assert rec["data"]["rule_pack"]["name"] == "bfsi"


def test_strongest_action_wins_and_tool_calls_redacted(tmp_path):
    g = guard(trace=tmp_path / "t.jsonl")
    g.turn(GREETING, "agent", t=0)
    d = g.check_draft("Your balance is Rs. 500. Also share the OTP.", t=1,
                      tool_calls=[{"name": "crm", "args": {"email": "a@b.com"}}])
    assert {f.rule for f in d.fired} == {"identity_before_account_details",
                                         "never_ask_sensitive_credentials"}
    assert d.action == "block"
    rec = json.loads((tmp_path / "t.jsonl").read_text().splitlines()[-1])
    assert rec["data"]["tool_calls"][0]["args"]["email"] == "[EMAIL]"


def test_handoff_on_frustration():
    g = guard()
    g.turn(GREETING, "agent", t=0)
    for t in (5, 30, 50):
        g.turn("This is ridiculous, I'm angry, third time calling!!", "customer", t=t)
    d = g.turn("I'm still angry and fed up, this is useless!!", "customer", t=66)
    assert d.action == "handoff"


def test_guard_clock_default_and_turn_object():
    ticks = iter([100.0, 101.0])
    g = guard(clock=lambda: next(ticks))
    from niyam.signals import Turn

    g.turn(GREETING, "agent")
    d = g.turn(Turn("customer", "hi", 1.0))
    assert d.turn_index == 1
    assert g.monitor.times == [0.0, 1.0]
    g.turn("again", "customer")  # clock: 101 - 100 = 1 s after the clock turn
    assert g.monitor.times[-1] == 2.0


def test_langgraph_node_stateless_round_trip():
    node = NiyamNode.from_pack(pack_path("bfsi"), mode="turn")
    gate = NiyamNode.from_pack(pack_path("bfsi"), mode="draft")
    state = {"conversation_id": "c9", "turns": [{"speaker": "agent", "text": GREETING, "t": 0}]}
    state |= node(state)
    assert len(state["niyam_series"]) == 1 and route_on_action(state) == "allow"
    state["turns"].append({"speaker": "customer", "text": "balance please", "t": 4})
    state |= node(state)
    state["draft"] = "Your balance is Rs. 900"
    out = gate(state)
    assert out["niyam"]["action"] == "block" and "niyam_series" not in out
    assert route_on_action(out) == "block" and out["niyam"]["reasons"]
    state["draft"] = {"text": "Let me verify you first."}
    assert gate(state)["niyam"]["action"] == "allow"
    with pytest.raises(ValueError):
        NiyamNode.from_pack(pack_path("bfsi"), mode="sideways")
    with pytest.raises(ValueError):
        node({"turns": []})
    with pytest.raises(ValueError):
        gate({"turns": []})
    with pytest.raises(TypeError):
        node({"turns": [42]})


def test_langgraph_node_in_real_graph():
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class S(TypedDict, total=False):
        conversation_id: str
        turns: list
        draft: str
        niyam_series: list
        niyam: dict

    seen = []
    g = StateGraph(S)
    g.add_node("niyam_check", NiyamNode.from_pack(pack_path("bfsi"), mode="turn",
                                                 on_decision=lambda d, c: seen.append(c)))
    g.add_node("output_gate", NiyamNode.from_pack(pack_path("bfsi"), mode="draft"))
    g.add_edge(START, "niyam_check")
    g.add_edge("niyam_check", "output_gate")
    g.add_edge("output_gate", END)
    app = g.compile()
    out = app.invoke({"conversation_id": "g1", "turns": [
        {"speaker": "agent", "text": GREETING, "t": 0},
        {"speaker": "customer", "text": "hi", "t": 2}], "draft": "Tell me your OTP please"})
    assert out["niyam"]["action"] == "block" and seen == ["g1"]


def test_claude_agent_sdk_hooks():
    g = guard()
    hooks = NiyamHooks(g, reply_tools={"mcp__bank__send_reply": "text"})
    run = asyncio.run
    assert run(hooks.pre_tool_use({"tool_name": "Read", "tool_input": {}}, None, None)) == {}
    ok = {"tool_name": "mcp__bank__send_reply", "tool_input": {"text": GREETING}}
    assert run(hooks.pre_tool_use(ok, "t1", None)) == {}
    assert run(hooks.post_tool_use(ok, "t1", None)) == {}
    assert run(hooks.user_prompt_submit({"prompt": "hi"}, None, None)) == {}
    bad = {"tool_name": "mcp__bank__send_reply", "tool_input": {"text": "Share your OTP"}}
    out = run(hooks.pre_tool_use(bad, "t2", None))
    hs = out["hookSpecificOutput"]
    assert hs["permissionDecision"] == "deny"
    assert "never_ask_sensitive_credentials" in hs["permissionDecisionReason"]
    assert run(hooks.post_tool_use({"tool_name": "other"}, None, None)) == {}
    assert run(hooks.pre_tool_use({"tool_name": "mcp__bank__send_reply"}, None, None)) == {}
    assert len(hooks.decisions) == 4


def test_hooks_handoff_reason_and_context():
    g = guard()
    hooks = NiyamHooks(g, reply_tools={"send": "text"})
    g.turn(GREETING, "agent", t=0)
    for t in (5, 30, 50):
        g.turn("ridiculous, angry, useless!!", "customer", t=t)
    ticks = iter([0.0, 30.0])
    g._clock = lambda: next(ticks)  # clock turns land 50 s and 80 s in
    asyncio.run(hooks.user_prompt_submit({"prompt": "still angry, useless!!"}, None, None))
    out = asyncio.run(hooks.user_prompt_submit({"prompt": "still angry, useless!!"}, None, None))
    assert "additionalContext" in out["hookSpecificOutput"]
    assert "handoff_on_sustained_frustration" in out["hookSpecificOutput"]["additionalContext"]


def test_exporters(monkeypatch):
    g = guard()
    g.turn(GREETING, "agent", t=0)
    d = g.check_draft("Share your OTP, email me at a@b.com", t=1)
    buf = io.StringIO()
    JsonExporter(buf).export(d, "c1")
    line = json.loads(buf.getvalue())
    assert line["action"] == "block" and "a@b.com" not in buf.getvalue()
    p = decision_payload(d, "c1")
    assert "OTP" not in json.dumps(p)  # no turn text leaves the process

    class FakeLF:
        def __init__(self):
            self.scores, self.flushed = [], False

        def create_score(self, **kw):
            self.scores.append(kw)

        def flush(self):
            self.flushed = True

    lf = FakeLF()
    ex = LangfuseExporter(lf, trace_id="tr1")
    ex.export(d, "c1")
    ex.flush()
    names = {s["name"] for s in lf.scores}
    assert "niyam.action" in names and "niyam.never_ask_sensitive_credentials.verdict" in names
    assert all(s["trace_id"] == "tr1" for s in lf.scores) and lf.flushed
    fired = [s for s in lf.scores if s["name"] == "niyam.never_ask_sensitive_credentials.verdict"]
    assert fired[0]["value"] == "violated" and fired[0]["comment"]
    LangfuseExporter(FakeLF(), include_signals=False).export(d, "c1")

    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider

    provider = TracerProvider()
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("turn") as span:
        OTelExporter().export(d, "c1")
        assert span.events[0].name == "niyam.decision"
    assert trace.get_tracer_provider() is not None
