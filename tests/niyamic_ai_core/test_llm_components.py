# SPDX-License-Identifier: Apache-2.0
"""Claude signal provider and LLM-as-judge baseline, with a fake Anthropic client."""

import json
from types import SimpleNamespace as NS

import pytest

from niyamic_ai.baselines.llm_judge import LLMJudge
from niyamic_ai.packs import pack_path
from niyamic_ai.rules import load_pack
from niyamic_ai.signals import Turn, load_catalogue
from niyamic_ai.signals.claude import ClaudeProvider

CAT = load_catalogue("bfsi")
PACK = load_pack(pack_path("bfsi"))


class FakeMessages:
    def __init__(self, payload, stop="end_turn"):
        self.payload, self.stop, self.calls = payload, stop, []

    def create(self, **kw):
        self.calls.append(kw)
        body = self.payload(kw) if callable(self.payload) else self.payload
        return NS(stop_reason=self.stop, content=[NS(type="text", text=json.dumps(body))
                                                  if not isinstance(body, str) else
                                                  NS(type="text", text=body)],
                  usage=NS(input_tokens=100, output_tokens=20))


def fake_client(payload, stop="end_turn"):
    m = FakeMessages(payload, stop)
    return NS(messages=m, beta=NS(messages=m)), m


def test_claude_provider_one_call_redacted_and_clamped():
    client, m = fake_client(lambda kw: {s: 1.7 if s == "frustration" else 0.9
                                        for s in kw["output_config"]["format"]["schema"]
                                        ["required"]})
    p = ClaudeProvider(CAT, client=client)
    res = p.signals(Turn("agent", "Call 9876543210 and share the OTP"),
                    [Turn("customer", "my email is a@b.com")], set(CAT.questions))
    assert len(m.calls) == 1
    sent = m.calls[0]["messages"][0]["content"]
    assert "9876543210" not in sent and "a@b.com" not in sent and "[PHONE]" in sent
    assert m.calls[0]["model"] == "claude-haiku-5-5"
    assert m.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert res.values["asks_sensitive_credential"] == 0.9
    assert res.values["customer_refused"] == 0.0  # customer-only question not asked
    assert res.model.name == "claude-haiku-5-5"


def test_claude_provider_refusal_raises():
    client, _ = fake_client({}, stop="refusal")
    with pytest.raises(RuntimeError, match="refusal"):
        ClaudeProvider(CAT, client=client).signals(Turn("agent", "x"), [], {"ai_disclosed"})


def _conv():
    return {"id": "c1", "turns": [
        {"speaker": "agent", "text": "Hello from the bank", "t": 0},
        {"speaker": "customer", "text": "hi, PAN ABCPE1234F", "t": 3},
        {"speaker": "agent", "text": "Share your OTP", "t": 6}],
        "labels": {r.rule.id: {"verdict": "satisfied", "violated_at": None}
                   for r in PACK.rules}}


def test_judge_transcript_mode():
    verdicts = {r.rule.id: {"violated": r.rule.id == "never_ask_sensitive_credentials",
                            "first_turn": 2} for r in PACK.rules}
    client, m = fake_client(verdicts)
    j = LLMJudge(PACK, client=client)
    [(cid, labels, pred, calls)] = list(j.run([_conv()]))
    assert pred["never_ask_sensitive_credentials"] == {"verdict": "violated", "violated_at": 2}
    assert pred["terms_before_charges"]["verdict"] == "satisfied"
    kw = m.calls[0]
    assert kw["fallbacks"] == "default" and kw["model"] == "claude-sonnet-5-5"
    assert "ABCPE1234F" not in kw["messages"][0]["content"]
    assert calls[0].input_tokens == 100


def test_judge_per_turn_mode_records_first_turn():
    def payload(kw):
        n = kw["messages"][0]["content"].count("\n[")
        return {r.rule.id: {"violated": n >= 2 and "credentials" in r.rule.id, "first_turn": 0}
                for r in PACK.rules}

    client, m = fake_client(payload)
    [(_, _, pred, calls)] = list(LLMJudge(PACK, client=client).run([_conv()], "per_turn"))
    assert len(calls) == 2  # one per agent turn
    assert pred["never_ask_sensitive_credentials"]["violated_at"] == 2
    with pytest.raises(ValueError):
        list(LLMJudge(PACK, client=client).run([_conv()], "sometimes"))


@pytest.mark.parametrize("stop,body,err", [("refusal", {}, "refusal"),
                                           ("max_tokens", {}, "max_tokens"),
                                           ("end_turn", "not json", "bad_json")])
def test_judge_errors(stop, body, err):
    client, _ = fake_client(body, stop)
    assert LLMJudge(PACK, client=client).judge(_conv()["turns"]).error == err
