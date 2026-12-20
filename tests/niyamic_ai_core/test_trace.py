# SPDX-License-Identifier: Apache-2.0
import json

import pytest

from niyamic_ai.packs import pack_path
from niyamic_ai.rules import load_pack
from niyamic_ai.trace import (
    GENESIS,
    TraceError,
    TraceWriter,
    canonical,
    is_trace,
    read_trace,
    record_hash,
    replay,
    verify_trace,
)


def _write(path, n=3, key=None):
    w = TraceWriter(path, key=key)
    for i in range(n):
        w.append("turn", {"i": i, "x": float("inf") if i == 1 else i})
    return w


def test_chain_verifies_and_continues(tmp_path):
    p = tmp_path / "t.jsonl"
    w = _write(p)
    res = verify_trace(p)
    assert res.ok and res.count == 3 and res.head == w.last
    w2 = TraceWriter(p)
    w2.append("turn", {"i": 3})
    assert verify_trace(p).count == 4
    assert read_trace(p)[0]["prev"] == GENESIS
    assert read_trace(p)[1]["data"]["x"] == "inf"


@pytest.mark.parametrize("attack", ["edit", "delete", "swap", "insert", "garbage"])
def test_tampering_detected(tmp_path, attack):
    p = tmp_path / "t.jsonl"
    _write(p, 4)
    lines = p.read_text().splitlines()
    if attack == "edit":
        rec = json.loads(lines[1])
        rec["data"]["i"] = 99
        lines[1] = json.dumps(rec)
    elif attack == "delete":
        del lines[1]
    elif attack == "swap":
        lines[1], lines[2] = lines[2], lines[1]
    elif attack == "insert":
        rec = json.loads(lines[1])
        lines.insert(2, json.dumps(rec))
    else:
        lines[2] = "{not json"
    p.write_text("\n".join(lines) + "\n")
    res = verify_trace(p)
    assert not res.ok
    with pytest.raises(TraceError):
        TraceWriter(p)


def test_rehashed_forgery_caught_by_mac(tmp_path):
    p = tmp_path / "t.jsonl"
    _write(p, 2, key="k1")
    assert verify_trace(p, key="k1").macs_checked == 2
    recs = read_trace(p)
    recs[1]["data"]["i"] = 42
    recs[1]["hash"] = record_hash(recs[1])  # attacker recomputes the hash
    p.write_text("\n".join(canonical(r).decode() for r in recs) + "\n")
    assert verify_trace(p).ok  # chain alone cannot catch a full rewrite of the tail
    assert not verify_trace(p, key="k1").ok
    assert not verify_trace(p, key="wrong").ok


def test_key_required_when_given(tmp_path):
    p = tmp_path / "t.jsonl"
    _write(p, 1)
    res = verify_trace(p, key="k")
    assert not res.ok and "no MAC" in res.errors[0]


def test_is_trace_and_not_a_record(tmp_path):
    p = tmp_path / "t.jsonl"
    _write(p, 1)
    assert is_trace(p)
    q = tmp_path / "r.json"
    q.write_text('{"results": {}}')
    assert not is_trace(q) and not is_trace(tmp_path / "missing")
    q.write_text('{"schema": "other"}\n')
    assert not verify_trace(q).ok
    (tmp_path / "e.jsonl").write_text("")
    assert not is_trace(tmp_path / "e.jsonl")


def test_replay_detects_altered_verdicts(tmp_path):
    from niyamic_ai.guard import Guard

    p = tmp_path / "t.jsonl"
    g = Guard.from_pack(pack_path("bfsi"), trace=p, conversation_id="c1")
    g.turn("Hi, I'm an AI assistant and this call is recorded.", "agent", t=0)
    g.check_draft("Please tell me your OTP", t=1)
    g.turn("ok", "customer", t=2)
    g.finish()
    pack = load_pack(pack_path("bfsi"))
    recs = read_trace(p)
    assert replay(recs, pack) == []
    recs[1]["data"]["verdicts"][5]["verdict"] = "satisfied"
    assert any("replay gives violated" in x for x in replay(recs, pack))
    recs[0]["data"]["verdicts"].append({"rule": "ghost", "verdict": "pending"})
    recs[2]["data"]["signals"] = {}
    out = "\n".join(replay(recs, pack))
    assert "not in the pack" in out and "cannot replay" in out
