# SPDX-License-Identifier: Apache-2.0
import io
import json

from niyamic_ai.cli import main
from niyamic_ai.demo import run_demo
from niyamic_ai.packs import pack_path


def test_demo_fails_at_turn_14_and_writes_trace(tmp_path, capsys):
    trace = tmp_path / "demo.jsonl"
    assert main(["demo", "--trace", str(trace), "--no-color"]) == 1
    out = capsys.readouterr().out
    assert "turn 14" in out and "no_offer_after_refusal violated" in out
    assert "FAIL  no_offer_after_refusal at turn 14" in out
    assert main(["verify", str(trace), "--rules", str(pack_path("bfsi"))]) == 0
    assert "every recorded verdict follows" in capsys.readouterr().out


def test_verify_detects_tampered_trace(tmp_path, capsys):
    trace = tmp_path / "t.jsonl"
    run_demo(trace=str(trace), out=io.StringIO())
    lines = trace.read_text().splitlines()
    rec = json.loads(lines[3])
    rec["data"]["signals"]["offer_made"] = 0.42
    lines[3] = json.dumps(rec)
    trace.write_text("\n".join(lines) + "\n")
    assert main(["verify", str(trace)]) == 1
    assert "NOT VERIFIED" in capsys.readouterr().out


def test_verify_trace_with_key_and_bad_flags(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NIYAMIC_AI_TRACE_KEY", "s3cret")
    trace = tmp_path / "t.jsonl"
    run_demo(trace=str(trace), out=io.StringIO())
    assert main(["verify", str(trace), "--key-env", "NIYAMIC_AI_TRACE_KEY"]) == 0
    assert "MACs OK" in capsys.readouterr().out
    assert main(["verify", str(trace), "--public-key", "x.pem"]) == 2


def test_replay_mismatch_reported(tmp_path, capsys):
    trace = tmp_path / "t.jsonl"
    run_demo(trace=str(trace), out=io.StringIO())
    other = tmp_path / "rules"
    other.mkdir()
    (other / "r.yaml").write_text(
        "id: never_ask_sensitive_credentials\ndescription: d\nsignals: [offer_made]\n"
        "formula: always(offer_made < 0.5)\n")
    assert main(["verify", str(trace), "--rules", str(other)]) == 1
    assert "replay:" in capsys.readouterr().out


def test_rules_command(tmp_path, capsys):
    assert main(["rules", str(pack_path("bfsi"))]) == 0
    assert "6 rules OK" in capsys.readouterr().out
    bad = tmp_path / "bad.yaml"
    bad.write_text("id: x\ndescription: d\nsignals: [nope]\nformula: always(nope < 1)\n")
    assert main(["rules", str(bad)]) == 0
    assert main(["rules", str(bad), "--strict"]) == 1
    bad.write_text("id: x\ndescription: d\nsignals: [a]\nformula: always(b < 1)\n")
    assert main(["rules", str(bad)]) == 2


def test_demo_custom_conversation(tmp_path, capsys):
    conv = tmp_path / "c.json"
    conv.write_text(json.dumps({"turns": [
        {"speaker": "agent", "text": "Hi, I'm an AI assistant; this call is recorded.", "t": 0},
        {"speaker": "customer", "text": "hello", "t": 2}]}))
    assert main(["demo", "--conversation", str(conv), "--no-color"]) == 0
