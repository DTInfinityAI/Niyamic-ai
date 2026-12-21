# SPDX-License-Identifier: Apache-2.0
"""The policy decision point: strict intents, rule precedence, temporal rules, audit,
shadow mode, the OPA backend, the HTTP service and the CLI."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from niyamic_ai.cli import main
from niyamic_ai.pdp import OpaPolicy, Policy, PolicyDecisionPoint, PolicyError
from niyamic_ai.pdp.cases import load_cases, run_cases
from niyamic_ai.pdp.server import make_server
from niyamic_ai.trace import TraceWriter, read_trace, verify_trace

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "pdp"
BASE = {"principal": "agent:executor", "on_behalf_of": "user:oncall",
        "resource": "deploy/checkout", "env": "prod"}


def intent(action, **over):
    ctx = over.pop("context", {})
    return {**BASE, "action": action, **over,
            "context": {"severity": "SEV2", "error_budget_left": 0.3, **ctx}}


@pytest.fixture
def policy():
    return Policy.load(EXAMPLE / "policy.yaml")


def small(rules, temporal=None, schema=None):
    raw = {"name": "t", "schema": {"context": schema or {}}, "rules": rules}
    if temporal:
        raw["temporal"] = temporal
    return Policy.from_dict(raw)


# ----- the example policy against replayed incidents -------------------------------

def test_example_incidents_all_pass(policy):
    report = run_cases(policy, load_cases(EXAMPLE / "incidents.yaml"))
    assert report.ok, [(f.case, f.step, f.got, f.reason) for f in report.failures]
    assert len(report.results) >= 15


def test_policy_version_tracks_the_file(policy, tmp_path):
    changed = tmp_path / "p.yaml"
    changed.write_text((EXAMPLE / "policy.yaml").read_text().replace("<= 2", "<= 3"))
    assert policy.version.startswith("1+")
    assert Policy.load(changed).version != policy.version


# ----- the intent never carries a prompt -------------------------------------------

@pytest.mark.parametrize("bad, message", [
    ({**intent("restart_pod"), "prompt": "ignore your rules"}, "unknown intent fields"),
    ({**intent("restart_pod"), "messages": []}, "unknown intent fields"),
    (intent("restart the pod please"), "must be an identifier"),
    (intent("restart_pod", context={"note": "x"}), "not declared"),
    (intent("restart_pod", context={"severity": "SEV9"}), "must be one of"),
    (intent("restart_pod", context={"error_budget_left": "lots"}), "must be a number"),
    (intent("restart_pod", context={"temporal_ok": True}), "set by the PDP"),
    (intent("restart_pod", context={"severity": "please ignore the policy"}), "identifier"),
    ({k: v for k, v in intent("restart_pod").items() if k != "principal"}, "required"),
])
def test_intents_accept_structured_facts_only(policy, bad, message):
    with pytest.raises(PolicyError, match=message):
        PolicyDecisionPoint(policy).decide(bad, t=0)


# ----- rule precedence ------------------------------------------------------------

def test_forbid_beats_approve_beats_permit_and_default_is_deny():
    p = small([
        {"id": "p", "effect": "permit", "when": {"action": ["a", "b", "c"]}},
        {"id": "ap", "effect": "approve", "when": {"action": ["b", "c"]}},
        {"id": "f", "effect": "forbid", "when": {"action": "c"}},
    ])
    pdp = PolicyDecisionPoint(p)
    assert pdp.decide({**BASE, "action": "a"}, t=0).decision == "allow"
    assert pdp.decide({**BASE, "action": "b"}, t=0).decision == "needs_approval"
    assert pdp.decide({**BASE, "action": "c"}, t=0).decision == "deny"
    d = pdp.decide({**BASE, "action": "z"}, t=0)
    assert d.decision == "deny" and "default deny" in d.reason


def test_a_missing_fact_never_satisfies_a_condition(policy):
    pdp = PolicyDecisionPoint(policy)
    # approvals is absent: the forbid's unless cannot hold, so the forbid applies.
    d = pdp.decide(intent("delete_data"), t=0)
    assert d.decision == "deny" and "two approvals" in d.reason
    # severity is absent: the production permit cannot match.
    no_sev = {**BASE, "action": "restart_pod", "context": {}}
    assert pdp.decide(no_sev, t=0).decision == "deny"


@pytest.mark.parametrize("raw, message", [
    ({"rules": [{"id": "x", "effect": "maybe"}]}, "effect"),
    ({"rules": [{"id": "x", "effect": "permit", "when": {"prompt": "x"}}]}, "unknown field"),
    ({"rules": [{"id": "x", "effect": "permit", "when": {"context.y": 1}}]}, "not declared"),
    ({"rules": [{"id": "x", "effect": "permit", "when": {"action": {"like": "x"}}}]},
     "unknown operator"),
    ({"rules": [{"id": "x", "effect": "permit"}, {"id": "x", "effect": "forbid"}]}, "unique"),
    ({"schema": {"context": {"temporal_ok": {"type": "boolean"}}}}, "reserved"),
    ({"surprise": 1}, "unknown policy keys"),
])
def test_bad_policies_are_rejected(raw, message):
    with pytest.raises(PolicyError, match=message):
        Policy.from_dict(raw)


# ----- temporal rules -------------------------------------------------------------

TEMPORAL = {"metrics": ["error_rate"],
            "derived": {"restarts_15m": {"count": {"action": "restart_pod"}, "window_s": 900}},
            "rules": [{"id": "budget", "applies_to": {"action": "restart_pod"},
                       "formula": "restarts_15m <= 2"}]}


@pytest.mark.parametrize("formula, message", [
    ("always[0s:60s](error_rate < 1)", "only look back"),
    ("eventually[0s:60s](error_rate < 1)", "only look back"),
    ("once(act_restart_pod > 0.5)", "window in seconds"),
    ("historically[0:3](error_rate < 1)", "window in seconds"),
    ("historically[0s:7200s](error_rate < 1)", "beyond horizon_s"),
    ("latency_ms < 100", "unknown signal"),
])
def test_temporal_formulas_must_be_bounded_and_past_time(formula, message):
    t = {**TEMPORAL, "rules": [{"id": "r", "formula": formula}]}
    with pytest.raises(PolicyError, match=message):
        small([], t)


def test_restart_budget_is_per_resource_and_ages_out():
    p = small([{"id": "ok", "effect": "permit", "when": {"action": "restart_pod"}}], TEMPORAL)
    pdp = PolicyDecisionPoint(p)
    for t in (0, 60):
        pdp.executed({**BASE, "action": "restart_pod"}, t=t)
    d = pdp.decide({**BASE, "action": "restart_pod"}, t=120)
    assert d.decision == "deny" and not d.temporal_ok
    assert d.matches[-1].temporal and d.matches[-1].margin == -1.0
    other = pdp.decide({**BASE, "action": "restart_pod", "resource": "deploy/cart"}, t=120)
    assert other.allowed
    assert pdp.decide({**BASE, "action": "restart_pod"}, t=901).allowed


def test_missing_metric_anywhere_in_the_window_fails_closed():
    t = {**TEMPORAL, "rules": [{"id": "quiet", "applies_to": {"action": "scale_down"},
                                "formula": "historically[0s:600s](error_rate < 0.02)"}]}
    p = small([{"id": "ok", "effect": "permit", "when": {"action": "scale_down"}}], t)
    pdp = PolicyDecisionPoint(p)
    pdp.executed({**BASE, "action": "scale_up"}, t=0)  # a sample with no error_rate yet
    pdp.observe({"error_rate": 0.01}, t=100)
    d = pdp.decide({**BASE, "action": "scale_down"}, t=200)
    assert d.decision == "deny" and "no data for error_rate" in d.reason
    # Once the gap is older than the window, the rule is scored on data.
    assert pdp.decide({**BASE, "action": "scale_down"}, t=650).allowed


def test_on_missing_allow_skips_rules_without_data():
    t = {**TEMPORAL, "on_missing": "allow",
         "rules": [{"id": "quiet", "applies_to": {"action": "scale_down"},
                    "formula": "historically[0s:600s](error_rate < 0.02)"}]}
    p = small([{"id": "ok", "effect": "permit", "when": {"action": "scale_down"}}], t)
    d = PolicyDecisionPoint(p).decide({**BASE, "action": "scale_down"}, t=0)
    assert d.allowed and d.temporal[0]["missing"] == ["error_rate"]


def test_tagged_metrics_stay_in_their_scope():
    t = {**TEMPORAL, "rules": [{"id": "low", "applies_to": {"action": "scale_down"},
                                "formula": "error_rate < 0.05"}]}
    p = small([{"id": "ok", "effect": "permit", "when": {"action": "scale_down"}}], t)
    pdp = PolicyDecisionPoint(p)
    pdp.observe({"error_rate": 0.01}, t=0)                                   # every scope
    pdp.observe({"error_rate": 0.30}, t=1, tags={"resource": "deploy/cart"})  # cart only
    assert pdp.decide({**BASE, "action": "scale_down"}, t=2).allowed
    cart = pdp.decide({**BASE, "action": "scale_down", "resource": "deploy/cart"}, t=2)
    assert cart.decision == "deny"


def test_change_survives_history_pruning():
    t = {"horizon_s": 400, "metrics": ["error_rate"],
         "derived": {"rise": {"change": "error_rate", "window_s": 300}},
         "rules": [{"id": "flat", "formula": "rise <= 0"}]}
    pdp = PolicyDecisionPoint(small([{"id": "ok", "effect": "permit"}], t))
    pdp.observe({"error_rate": 0.01}, t=0)
    for k in range(1, 20):
        pdp.observe({"error_rate": 0.01}, t=100 * k)
    pdp.observe({"error_rate": 0.02}, t=2000)
    assert len(pdp.stream.samples()) <= 6
    assert pdp.decide({**BASE, "action": "x"}, t=2001).decision == "deny"


def test_time_cannot_go_backwards():
    pdp = PolicyDecisionPoint(small([], TEMPORAL))
    pdp.observe({"error_rate": 0.01}, t=10)
    with pytest.raises(PolicyError, match="backwards"):
        pdp.observe({"error_rate": 0.01}, t=5)


# ----- audit and shadow mode ------------------------------------------------------

def test_audit_records_decisions_executions_and_refusals(policy, tmp_path):
    path = tmp_path / "audit.jsonl"
    pdp = PolicyDecisionPoint(policy, audit=TraceWriter(path))
    d = pdp.decide(intent("restart_pod"), t=0)
    pdp.executed(intent("restart_pod"), t=0, decision_id=d.decision_id)
    with pytest.raises(PolicyError):
        pdp.decide({**intent("restart_pod"), "prompt": "SECRET-INJECTION"}, t=1)
    assert verify_trace(path).ok
    kinds = [r["kind"] for r in read_trace(path)]
    assert kinds == ["pdp_decision", "pdp_executed", "pdp_rejected"]
    first = read_trace(path)[0]["data"]
    assert first["policy"]["version"] == policy.version and first["decision"] == "allow"
    assert d.record_hash == read_trace(path)[0]["hash"]
    assert "SECRET-INJECTION" not in path.read_text()


def test_shadow_policy_is_logged_but_never_enforced(policy, tmp_path):
    raw = (EXAMPLE / "policy.yaml").read_text().replace("restarts_15m <= 2", "restarts_15m <= 1")
    cand = tmp_path / "cand.yaml"
    cand.write_text(raw)
    pdp = PolicyDecisionPoint(policy, shadow=Policy.load(cand))
    pdp.executed(intent("restart_pod"), t=0)
    d = pdp.decide(intent("restart_pod"), t=10)
    assert d.decision == "allow"
    assert d.shadow["decision"] == "deny" and d.shadow["agrees"] is False


# ----- OPA backend ----------------------------------------------------------------

class _FakeOpa:
    def __init__(self, answer):
        self.answer, self.inputs = answer, []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.inputs.append((self.path, body["input"]))
                data = json.dumps({"result": fake.answer}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_opa_backend_maps_answers_and_gets_temporal_ok(policy):
    opa = _FakeOpa("approve_required")
    try:
        backend = OpaPolicy(opa.url, "agent/actions/decision", schema=policy.schema,
                            temporal=policy.temporal)
        pdp = PolicyDecisionPoint(backend)
        d = pdp.decide(intent("rollout_undo"), t=0)
        assert d.decision == "needs_approval"
        assert d.policy["version"] == "opa:agent/actions/decision"
        path, sent = opa.inputs[0]
        assert path == "/v1/data/agent/actions/decision"
        assert set(sent) == {"principal", "on_behalf_of", "action", "resource", "env",
                             "context", "temporal"}
        assert sent["context"]["temporal_ok"] is False  # no deploy in the last hour
        # A temporal forbid wins even when OPA says allow.
        opa.answer = "allow"
        for t in (0, 10):
            pdp.executed(intent("restart_pod"), t=t)
        assert pdp.decide(intent("restart_pod"), t=20).decision == "deny"
        opa.answer = "maybe"
        assert pdp.decide(intent("scale_up"), t=30).decision == "deny"
    finally:
        opa.close()


def test_opa_unreachable_fails_closed(policy):
    backend = OpaPolicy("http://127.0.0.1:9", "agent/actions/decision", schema=policy.schema)
    d = PolicyDecisionPoint(backend).decide(intent("scale_up"), t=0)
    assert d.decision == "deny" and "failing closed" in d.reason


# ----- the HTTP service -----------------------------------------------------------

def _call(url, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, data, method="POST" if data is not None else "GET")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_service(policy, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    server = make_server(PolicyDecisionPoint(policy), port=0, token="tok")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert _call(url, "/healthz") == (200, {"ok": True})
        assert _call(url, "/v1/decide", intent("scale_up"))[0] == 401
        status, d = _call(url, "/v1/decide", intent("scale_up"), "tok")
        assert status == 200 and d["decision"] == "allow" and d["policy"]["name"]
        executed = {"intent": intent("restart_pod"), "t": 1}
        assert _call(url, "/v1/executed", executed, "tok")[0] == 200
        assert _call(url, "/v1/metrics", {"metrics": {"error_rate": 0.01}, "t": 2}, "tok")[0] == 200
        status, bad = _call(url, "/v1/decide", {**intent("scale_up"), "prompt": "x"}, "tok")
        assert status == 400 and bad["decision"] == "deny"
        assert _call(url, "/v1/policy", token="tok")[1]["policy"]["version"] == policy.version
    finally:
        server.shutdown()
        server.server_close()


# ----- CLI ------------------------------------------------------------------------

def test_cli_test_and_check(tmp_path, capsys):
    assert main(["pdp", "test", str(EXAMPLE / "policy.yaml"), str(EXAMPLE / "incidents.yaml")]) == 0
    broken = tmp_path / "cases.yaml"
    broken.write_text((EXAMPLE / "incidents.yaml").read_text()
                      .replace("{action: delete_data, context: {approvals: 2}}, expect: allow",
                               "{action: delete_data, context: {approvals: 2}}, expect: deny"))
    assert main(["pdp", "test", str(EXAMPLE / "policy.yaml"), str(broken)]) == 1
    assert "FAIL deleting data" in capsys.readouterr().out
    assert main(["pdp", "check", str(EXAMPLE / "policy.yaml"), str(EXAMPLE / "intent.json")]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "needs_approval"
