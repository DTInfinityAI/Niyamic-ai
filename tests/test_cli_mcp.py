# SPDX-License-Identifier: Apache-2.0
"""CLI: niyamic-ai test --junit, niyamic-ai approve, niyamic-ai env build."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from niyamic_ai.cli import main
from niyamic_ai.mcp.approval import check_token
from niyamic_ai.mcp.workspace import Workspace


def test_niyamic_ai_test_junit(fake_matlab, battery_example, tmp_path, capsys):
    junit = tmp_path / "out" / "junit.xml"
    code = main(["test", str(battery_example / "run_tuned.yaml"), "--runs", "60",
                 "--junit", str(junit)])
    assert code == 0
    root = ET.parse(junit).getroot()
    assert root.get("failures") == "0" and root.find("testsuite") is not None
    code = main(["test", str(battery_example / "run.yaml"), "--runs", "20"])
    assert code == 1 and "MISMATCH" in capsys.readouterr().out
    assert main(["test", str(battery_example / "run.yaml"), "--runs", "20",
                 "--expect", "FAIL"]) == 0


def test_niyamic_ai_approve(tmp_path, monkeypatch, odd_doc, capsys):
    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", "approval-key-for-tests-0123456789")
    ws = Workspace(tmp_path)
    odd_id = ws.put_odd(odd_doc)
    monkeypatch.setattr("builtins.input", lambda prompt: "nope")
    assert main(["approve", odd_id, "--root", str(tmp_path)]) == 1
    assert main(["approve", odd_id, "--root", str(tmp_path), "--yes"]) == 0
    token = capsys.readouterr().out.strip().splitlines()[-1]
    assert check_token(odd_id, odd_doc, token)
    assert main(["approve", "../../x", "--root", str(tmp_path), "--yes"]) == 2


def test_env_build(battery_example, tmp_path, capsys):
    envs = tmp_path / "envs"
    assert main(["env", "build", str(battery_example / "odd.yaml"), "--options",
                 str(battery_example / "cell.yaml"), "--envs-dir", str(envs)]) == 0
    out = capsys.readouterr().out
    assert "niyamic_ai_ecm_simulate.m" in out and len(list(envs.iterdir())) == 1


def test_mcp_serve_help(capsys):
    with pytest.raises(SystemExit):
        main(["mcp", "serve", "--help"])
    assert "--transport" in capsys.readouterr().out
