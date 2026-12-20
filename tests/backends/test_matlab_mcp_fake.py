# SPDX-License-Identifier: Apache-2.0
"""The matlab_mcp backend against the fake MATLAB MCP server (no MATLAB needed)."""
from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

import pytest
import yaml

from niyamic_ai.backends.matlab_mcp import MatlabMCPBackend, controller_settings
from niyamic_ai.config import load_run_config
from niyamic_ai.runner import execute
from niyamic_ai.testing import VerdictMismatch, assert_verdict

FAKE = Path(__file__).resolve().parents[1] / "fakes" / "matlab_mcp_server.py"


def run(example, name="run.yaml", runs=60, pass_env=None, **kw):
    if pass_env:  # the server only sees allowlisted variables; the fake's switches included
        cfg = yaml.safe_load((example / name).read_text())
        cfg["backend"]["options"]["pass_env"] = pass_env
        name = "with_env.yaml"
        (example / name).write_text(yaml.safe_dump(cfg))
    cfg = load_run_config(example / name, runs=runs)
    return execute(cfg, **kw)


def test_baseline_fails_tuned_passes(fake_matlab, battery_example):
    base = run(battery_example)
    assert base.result.status == "FAIL"
    per_spec = base.report["results"]["per_spec"]
    assert per_spec["no_overvoltage"]["failures"] == 60
    tuned = run(battery_example, "run_tuned.yaml", runs=80)
    assert tuned.result.status == "PASS"
    cfg = tuned.report["inputs"]["backend_config"]
    assert cfg["model_tests"]["passed"] is True
    assert "R2025b" in cfg["matlab"]["detected"]
    assert cfg["batches"] == 2  # 80 runs in batches of 50
    env = cfg["environment"]
    from niyamic_ai.envbuild.matlab_ecm import MatlabECMBuilder

    assert set(env["files"]) == {"params.json", *MatlabECMBuilder().template_files()}
    manifest = json.loads((battery_example / ".niyamic-ai" / "envs" / env["hash"]
                           / "manifest.json").read_text())
    assert "run_matlab_file" in manifest["tools"]["matlab_mcp_server"]


def test_assert_verdict(fake_matlab, battery_example, tmp_path):
    out = assert_verdict(battery_example / "run_tuned.yaml", "PASS", runs=60,
                         junit=tmp_path / "junit.xml")
    assert out.result.status == "PASS" and "<testsuite" in (tmp_path / "junit.xml").read_text()
    with pytest.raises(VerdictMismatch, match="no_overvoltage"):
        assert_verdict(battery_example / "run.yaml", "PASS", runs=20)


def test_only_documented_tools_with_generated_paths(fake_matlab, battery_example, tmp_path,
                                                     monkeypatch):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_MATLAB_LOG", str(log))
    run(battery_example, "run_tuned.yaml", runs=10, pass_env=["FAKE_MATLAB_LOG"])
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert [c["tool"] for c in calls] == ["detect_matlab_toolboxes", "run_matlab_test_file",
                                         "run_matlab_file"]
    for c in calls[1:]:
        path = Path(c["arguments"]["script_path"])
        assert path.is_absolute() and battery_example / ".niyamic-ai" in path.parents


def test_scenario_errors_are_recorded(fake_matlab, battery_example, monkeypatch):
    monkeypatch.setenv("FAKE_MATLAB_FAIL_IDS", "s00001,s00003")
    out = run(battery_example, "run_tuned.yaml", runs=10, pass_env=["FAKE_MATLAB_FAIL_IDS"])
    errors = [r for r in out.report["runs"] if r.get("error")]
    assert len(errors) == 2 and all("injected failure" in r["error"] for r in errors)
    assert out.report["results"]["n_errors"] == 2


def test_failing_model_tests_stop_the_run(fake_matlab, battery_example, monkeypatch):
    monkeypatch.setenv("FAKE_MATLAB_FAIL_TESTS", "1")
    with pytest.raises(RuntimeError, match="model's own unit tests failed"):
        run(battery_example, "run_tuned.yaml", runs=5, pass_env=["FAKE_MATLAB_FAIL_TESTS"])


def test_environment_is_allowlisted(fake_matlab, battery_example, monkeypatch):
    monkeypatch.setenv("FAKE_MATLAB_FAIL_TESTS", "1")  # not passed on: tests still pass
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-" + "z" * 40)
    out = run(battery_example, "run_tuned.yaml", runs=5)
    assert out.report["inputs"]["backend_config"]["model_tests"]["passed"]


def test_missing_command(battery_example, monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.delenv("NIYAMIC_AI_MATLAB_MCP", raising=False)
    with pytest.raises(RuntimeError, match="NIYAMIC_AI_MATLAB_MCP"):
        run(battery_example, "run_tuned.yaml", runs=5)


def test_bundle_for_other_odd_rejected(fake_matlab, battery_example):
    run(battery_example, "run_tuned.yaml", runs=5)
    env = next((battery_example / ".niyamic-ai" / "envs").iterdir())
    odd = yaml.safe_load((battery_example / "odd.yaml").read_text())
    odd["parameters"][0]["range"] = [0, 30]
    (battery_example / "odd.yaml").write_text(yaml.safe_dump(odd))
    cfg = yaml.safe_load((battery_example / "run_tuned.yaml").read_text())
    cfg["backend"]["options"] = {"env": str(env)}
    (battery_example / "pinned.yaml").write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match="different ODD"):
        run(battery_example, "pinned.yaml", runs=5)


def test_options_and_policy_checks():
    with pytest.raises(ValueError, match="exactly one"):
        MatlabMCPBackend()
    with pytest.raises(ValueError, match="24-character"):
        MatlabMCPBackend(env_hash="../../x")
    with pytest.raises(TypeError, match="matlab_params"):
        controller_settings(object())

    class P:
        def __init__(self, **v):
            self.v = v

        def matlab_params(self):
            return self.v

    with pytest.raises(ValueError, match="missing"):
        controller_settings(P(cc_c_rate=1.0))
    ok = dict(cc_c_rate=1, cv_voltage=4.1, cv_gain=1, derate_start_c=40, derate_end_c=50,
              cold_limit_c=5, cold_c_rate=0.1, soc_stop=0.9)
    assert controller_settings(P(**ok))["cv_voltage"] == 4.1
    with pytest.raises(ValueError, match="finite"):
        controller_settings(P(**{**ok, "cv_voltage": "4.1; system('id')"}))


@pytest.mark.matlab
@pytest.mark.skipif(not os.environ.get("NIYAMIC_AI_MATLAB_MCP")
                    or str(FAKE) in os.environ.get("NIYAMIC_AI_MATLAB_MCP", ""),
                    reason="needs a real MATLAB MCP server: set NIYAMIC_AI_MATLAB_MCP")
def test_real_matlab(battery_example):
    """On a machine with MATLAB: the generated model passes its own tests and the tuned
    controller passes. Run with: NIYAMIC_AI_MATLAB_MCP='matlab-mcp-server ...' pytest -m matlab"""
    out = run(battery_example, "run_tuned.yaml", runs=60)
    assert out.report["inputs"]["backend_config"]["model_tests"]["passed"]
    assert out.result.status == "PASS"


def test_fake_runs_standalone(tmp_path):
    """The fake is a real stdio MCP server process."""
    pytest.importorskip("mcp")
    from niyamic_ai.backends.matlab_mcp import MatlabMCPClient

    client = MatlabMCPClient(shlex.split(f"{shlex.quote(sys.executable)} {FAKE}")).start()
    try:
        assert {"run_matlab_file", "run_matlab_test_file", "detect_matlab_toolboxes",
                "check_matlab_code", "evaluate_matlab_code"} <= set(client.tools)
        ok, text = client.call("run_matlab_file", {"script_path": str(tmp_path / "x.m")}, 30)
        assert not ok and "only runs" in text
    finally:
        client.close()


def test_simscape_config_runs_its_gates(fake_matlab, battery_example, tmp_path, monkeypatch):
    """Plumbing only: the fake has no Simscape, so it runs the reference model."""
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_MATLAB_LOG", str(log))
    out = run(battery_example, "run_tuned_simscape.yaml", runs=60,
              pass_env=["FAKE_MATLAB_LOG"])
    assert out.result.status == "PASS"
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert Path(calls[1]["arguments"]["script_path"]).name == "test_niyamic_ai_ssc.m"
    env = out.report["inputs"]["backend_config"]["environment"]
    params = json.loads((battery_example / ".niyamic-ai" / "envs" / env["hash"]
                         / "params.json").read_text())
    assert params["model"] == "simscape_battery" and "unverified" in params["note"]


@pytest.mark.matlab
@pytest.mark.skipif(not os.environ.get("NIYAMIC_AI_MATLAB_MCP")
                    or str(FAKE) in os.environ.get("NIYAMIC_AI_MATLAB_MCP", "")
                    or os.environ.get("NIYAMIC_AI_MATLAB_SIMSCAPE") != "1",
                    reason="needs a real MATLAB MCP server with Simscape Battery: set "
                           "NIYAMIC_AI_MATLAB_MCP and NIYAMIC_AI_MATLAB_SIMSCAPE=1")
def test_real_simscape(battery_example):
    """On MATLAB with Simscape Battery: the plant passes preflight and agrees with the ECM
    reference, then the tuned controller passes on it. A failure here lists the toolbox names
    to correct in build.simscape_names."""
    out = run(battery_example, "run_tuned_simscape.yaml", runs=60)
    assert out.report["inputs"]["backend_config"]["model_tests"]["passed"]
    assert out.result.status == "PASS"
