# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import xml.etree.ElementTree as ET

from niyamic_ai.ledger.junit import spec_status, to_junit


def est(failures, n, lower, upper):
    return {"failures": failures, "n": n, "estimate": failures / n, "lower": lower,
            "upper": upper, "confidence": 0.95, "method": "clopper-pearson"}


def report(status="PASS"):
    return {
        "created_at": "2026-10-08T00:00:00+00:00", "niyamic_ai_version": "0.8.0",
        "inputs": {
            "odd": {"name": "o", "version": "1"}, "odd_sha256": "a" * 64,
            "policy": "m:P", "policy_name": "bms", "policy_version": "1.1",
            "verdict_config": {"max_failure_prob": 0.05, "fail_on": ["critical", "major"]},
            "specs": [
                {"name": "safe", "severity": "critical", "formula": "always(x <= 1)",
                 "description": "x stays below 1 & <never> above"},
                {"name": "maybe", "severity": "major", "formula": "always(y <= 1)"},
                {"name": "nice", "severity": "minor", "formula": "eventually(z >= 1)"},
            ]},
        "runs": [{"duration_s": 0.5}, {"duration_s": 0.25}],
        "results": {
            "verdict": {"status": status, "reasons": ["because"]},
            "failure_probability": est(0, 100, 0.0, 0.03),
            "per_spec": {"safe": est(0, 100, 0.0, 0.03), "maybe": est(4, 100, 0.01, 0.1),
                         "nice": est(60, 100, 0.5, 0.7)},
            "n_runs": 100, "n_errors": 0},
        "integrity": {"body_sha256": "d" * 64},
    }


def test_spec_status_rule():
    assert spec_status(est(0, 100, 0, 0.03), 0.05) == "PASS"
    assert spec_status(est(20, 100, 0.12, 0.3), 0.05) == "FAIL"
    assert spec_status(est(4, 100, 0.01, 0.1), 0.05) == "INCONCLUSIVE"


def test_junit_structure():
    root = ET.fromstring(to_junit(report()))
    suite = root.find("testsuite")
    assert suite.get("name") == "niyamic_ai.bms" and suite.get("tests") == "4"
    assert suite.get("failures") == "1" and root.get("failures") == "1"
    props = {p.get("name"): p.get("value") for p in suite.iter("property")}
    assert props["report_digest"] == "d" * 64 and props["signed"] == "false"
    cases = {c.get("name"): c for c in suite.iter("testcase")}
    assert set(cases) == {"verdict", "safe", "maybe", "nice"}
    assert cases["verdict"].find("failure") is None
    assert cases["safe"].find("failure") is None
    assert cases["maybe"].find("failure").get("type") == "INCONCLUSIVE"
    assert cases["nice"].find("failure") is None  # minor: informational
    assert "informational" in cases["nice"].find("system-out").text
    assert "<never>" in cases["safe"].find("system-out").text  # escaped, round-trips


def test_junit_failed_verdict_and_many_reports():
    root = ET.fromstring(to_junit([report("FAIL"), report()]))
    suites = root.findall("testsuite")
    assert len(suites) == 2 and root.get("tests") == "8" and root.get("failures") == "3"
    verdict = next(c for c in suites[0].iter("testcase") if c.get("name") == "verdict")
    assert verdict.find("failure").get("type") == "FAIL"
