# SPDX-License-Identifier: Apache-2.0
"""Definition of done: the server as a real process over stdio and over HTTP, and jobs that
survive a server restart."""
from __future__ import annotations

import os
import shlex
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

pytest.importorskip("mcp.server.mcpserver")

import anyio  # noqa: E402
from mcp.client.client import Client  # noqa: E402
from mcp.client.stdio import StdioServerParameters  # noqa: E402

from niyamic_ai.mcp.approval import approval_token  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BATTERY = ROOT / "examples" / "battery_bms"
FAKE = ROOT / "tests" / "fakes" / "matlab_mcp_server.py"
KEY = "approval-key-for-tests-0123456789"
TOKEN = "mcp-http-token-for-tests-0123456789abcdef"


def workspace(tmp_path: Path) -> Path:
    shutil.copy(BATTERY / "policy.py", tmp_path / "policy.py")
    (tmp_path / "policies.yaml").write_text(yaml.safe_dump({"policies": {
        "bms-baseline": {"factory": "policy.py:baseline", "version": "1.0.0"},
        "bms-tuned": {"factory": "policy.py:tuned", "version": "1.1.0"}}}))
    return tmp_path


def server_env(**extra: str) -> dict[str, str]:
    return {"NIYAMIC_AI_APPROVAL_KEY": KEY, "NIYAMIC_AI_SECRETS_FILE": os.devnull,
            "NIYAMIC_AI_MATLAB_MCP": f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE))}",
            **extra}


async def ok(c, name, args):
    r = await c.call_tool(name, args)
    assert not r.is_error, [getattr(x, "text", x) for x in r.content]
    return r.structured_content


async def prepare(c, monkeypatch) -> dict:
    """Validate and approve the battery ODD, validate specs, build the environment."""
    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", KEY)
    load = lambda name: yaml.safe_load((BATTERY / name).read_text())  # noqa: E731
    odd, specs, cell = load("odd.yaml"), load("specs.yaml"), load("cell.yaml")["cell"]
    assert (await ok(c, "niyamic_ai_ontology_resolve", {"phrases": ["SOH"], "ontology": "battery"})
            )["results"][0]["match"] == "state_of_health"
    v = await ok(c, "niyamic_ai_validate", {"odd": odd, "specs": specs})
    odd_id, specs_id = v["odd"]["odd_id"], v["specs"]["specs_id"]
    await ok(c, "niyamic_ai_approve_odd", {"odd_id": odd_id,
                                      "approval_token": approval_token(odd_id, odd)})
    env = await ok(c, "niyamic_ai_build_environment", {"odd_id": odd_id, "options": {"cell": cell}})
    return {"odd_id": odd_id, "specs_id": specs_id, "env_hash": env["env_hash"]}


def run_args(ids: dict, policy: str, runs: int) -> dict:
    return {"odd_id": ids["odd_id"], "specs_id": ids["specs_id"], "policy": policy,
            "config": {"backend": {"type": "matlab_mcp",
                                   "options": {"env_hash": ids["env_hash"]}},
                       "runs": runs, "seed": 5}}


async def verdict(c, job_id: str) -> str:
    for _ in range(1200):
        st = await ok(c, "niyamic_ai_job_status", {"job_id": job_id})
        if st["state"] in ("succeeded", "failed"):
            break
        await anyio.sleep(0.1)
    assert st["state"] == "succeeded", st
    return (await ok(c, "niyamic_ai_job_result", {"job_id": job_id}))["verdict"]["status"]


def test_stdio_process(tmp_path, monkeypatch):
    """What Claude Code runs: `niyamic-ai-mcp --transport stdio`."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "niyamic_ai.mcp.server", "--transport", "stdio", "--root",
              str(workspace(tmp_path))],
        env=server_env())

    async def main():
        async with Client(params) as c:
            ids = await prepare(c, monkeypatch)
            base = await ok(c, "niyamic_ai_run", run_args(ids, "bms-baseline", 30))
            tuned = await ok(c, "niyamic_ai_run", run_args(ids, "bms-tuned", 60))
            assert await verdict(c, base["job_id"]) == "FAIL"
            assert await verdict(c, tuned["job_id"]) == "PASS"
    anyio.run(main)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_server(tmp_path):
    port = free_port()
    env = {**os.environ, **server_env(NIYAMIC_AI_MCP_TOKEN=TOKEN)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "niyamic_ai.mcp.server", "--transport", "http", "--port", str(port),
         "--auth", "token", "--root", str(workspace(tmp_path))],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(300):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                break
        if proc.poll() is not None:
            raise AssertionError(proc.stderr.read().decode())
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    proc.terminate()
    proc.wait(10)


def test_http_bearer_auth_and_fast_run(http_server, monkeypatch):
    import httpx2
    from mcp.client.streamable_http import streamable_http_client

    r = httpx2.post(http_server, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    r = httpx2.post(http_server, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={"Authorization": "Bearer wrong-token"})
    assert r.status_code == 401

    async def main():
        http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60)
        async with Client(streamable_http_client(http_server, http_client=http)) as c:
            ids = await prepare(c, monkeypatch)
            start = time.perf_counter()
            job = await ok(c, "niyamic_ai_run", run_args(ids, "bms-tuned", 60))
            assert time.perf_counter() - start < 1.0  # queued, not run, inside the call
            assert job["state"] == "queued"
            assert await verdict(c, job["job_id"]) == "PASS"
    anyio.run(main)


def test_job_survives_restart(tmp_path, fake_matlab, monkeypatch):
    from niyamic_ai.mcp.models import EnvOptionsInput, RunConfigInput
    from niyamic_ai.mcp.service import NiyamicAiService
    from niyamic_ai.mcp.workspace import Workspace

    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", KEY)
    ws = Workspace(workspace(tmp_path))
    first = NiyamicAiService(ws, start_jobs=False)  # a server that dies before running the job
    odd = yaml.safe_load((BATTERY / "odd.yaml").read_text())
    v = first.validate(odd, yaml.safe_load((BATTERY / "specs.yaml").read_text()))
    odd_id, specs_id = v["odd"]["odd_id"], v["specs"]["specs_id"]
    first.approve_odd(odd_id, approval_token(odd_id, odd))
    cell = yaml.safe_load((BATTERY / "cell.yaml").read_text())["cell"]
    env = first.build_environment(odd_id, options=EnvOptionsInput(cell=cell))
    job = first.run(odd_id, specs_id, "bms-tuned", RunConfigInput.model_validate(
        {"backend": {"type": "matlab_mcp", "options": {"env_hash": env["env_hash"]}},
         "runs": 60}))
    claimed = first.jobs.claim()  # it was running when the server stopped
    assert claimed.id == job["job_id"]
    first.close()

    second = NiyamicAiService(Workspace(tmp_path))  # restart: re-queues and runs it
    try:
        for _ in range(600):
            if second.job_status(job["job_id"])["state"] in ("succeeded", "failed"):
                break
            time.sleep(0.1)
        result = second.job_result(job["job_id"])
        assert result["verdict"]["status"] == "PASS"
        assert second.job_status(job["job_id"])["attempts"] == 2
        assert second.verify_report(result["report_digest"])["verified"]
    finally:
        second.close()
