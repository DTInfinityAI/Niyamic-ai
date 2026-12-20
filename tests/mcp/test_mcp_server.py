# SPDX-License-Identifier: Apache-2.0
"""The MCP server end to end, through the SDK's in-process client and the fake MATLAB server."""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

import pytest
import yaml

pytest.importorskip("mcp.server.mcpserver")

import anyio  # noqa: E402
from mcp.client.client import Client  # noqa: E402

from niyamic_ai.mcp.approval import approval_token  # noqa: E402
from niyamic_ai.mcp.server import APPROVAL_META, build_server  # noqa: E402
from niyamic_ai.mcp.service import NiyamicAiService  # noqa: E402
from niyamic_ai.mcp.workspace import Workspace  # noqa: E402

BATTERY = Path(__file__).resolve().parents[2] / "examples" / "battery_bms"
WRITES = {"niyamic_ai_author_odd", "niyamic_ai_validate", "niyamic_ai_approve_odd",
          "niyamic_ai_build_environment",
          "niyamic_ai_run"}


@pytest.fixture
def service(tmp_path, monkeypatch, fake_matlab):
    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", "approval-key-for-tests-0123456789")
    shutil.copy(BATTERY / "policy.py", tmp_path / "policy.py")
    (tmp_path / "policies.yaml").write_text(yaml.safe_dump({"policies": {
        "bms-tuned": {"factory": "policy.py:tuned", "version": "1.1.0"},
        "bms-baseline": {"factory": "policy.py:baseline", "version": "1.0.0"}}}))
    svc = NiyamicAiService(Workspace(tmp_path))
    yield svc
    svc.close()


def docs():
    load = lambda name: yaml.safe_load((BATTERY / name).read_text())  # noqa: E731
    return load("odd.yaml"), load("specs.yaml"), load("cell.yaml")["cell"]


def call(server, script):
    async def main():
        async with Client(server) as c:
            return await script(c)
    return anyio.run(main)


async def ok(c, name, args):
    r = await c.call_tool(name, args)
    assert not r.is_error, [getattr(x, "text", x) for x in r.content]
    return r.structured_content


async def refused(c, name, args) -> str:
    r = await c.call_tool(name, args)
    assert r.is_error
    return " ".join(getattr(x, "text", "") for x in r.content)


async def wait_job(c, job_id, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = await ok(c, "niyamic_ai_job_status", {"job_id": job_id})
        if st["state"] in ("succeeded", "failed"):
            return st
        await anyio.sleep(0.1)
    raise AssertionError("job did not finish")


def test_tools_and_annotations(service):
    server = build_server(service)

    async def script(c):
        tools = {t.name: t for t in (await c.list_tools()).tools}
        assert set(tools) == {"niyamic_ai_ontology_resolve", "niyamic_ai_author_odd",
                              "niyamic_ai_validate", "niyamic_ai_approve_odd",
                              "niyamic_ai_build_environment", "niyamic_ai_run",
                              "niyamic_ai_job_status", "niyamic_ai_job_result",
                              "niyamic_ai_test_report",
                              "niyamic_ai_verify_report", "niyamic_ai_plan"}
        for name, t in tools.items():
            assert t.annotations.read_only_hint is (name not in WRITES)
            assert t.meta[APPROVAL_META] is (name in WRITES)
            assert t.input_schema.get("additionalProperties") is False
        prompts = [p.name for p in (await c.list_prompts()).prompts]
        assert prompts == ["evaluate_policy"]
        templates = {t.uri_template for t in (await c.list_resource_templates())
                     .resource_templates}
        assert {"niyamic-ai://ontology/{pack}", "niyamic-ai://odd/{odd_id}", "niyamic-ai://env/{env_hash}",
                "niyamic-ai://report/{digest}"} <= templates
    call(server, script)


def test_full_flow_baseline_fails_tuned_passes(service):
    server = build_server(service)
    odd, specs, cell = docs()

    async def script(c):
        res = await ok(c, "niyamic_ai_ontology_resolve",
                       {"phrases": ["water temperature"], "ontology": "battery"})
        assert res["results"][0]["match"] == "ambient_temp_C"
        v = await ok(c, "niyamic_ai_validate", {"odd": odd, "specs": specs})
        odd_id, specs_id = v["odd"]["odd_id"], v["specs"]["specs_id"]
        assert "not approved" in await refused(
            c, "niyamic_ai_build_environment", {"odd_id": odd_id, "options": {"cell": cell}})
        assert "not valid" in await refused(
            c, "niyamic_ai_approve_odd", {"odd_id": odd_id, "approval_token": "va1-" + "0" * 40})
        token = approval_token(odd_id, odd)  # what `niyamic-ai approve` prints for the human
        assert (await ok(c, "niyamic_ai_approve_odd",
                         {"odd_id": odd_id, "approval_token": token}))["approved"]
        env = await ok(c, "niyamic_ai_build_environment", {"odd_id": odd_id,
                                                      "options": {"cell": cell}})
        verdicts = {}
        for policy in ("bms-baseline", "bms-tuned"):
            job = await ok(c, "niyamic_ai_run", {
                "odd_id": odd_id, "specs_id": specs_id, "policy": policy,
                "config": {"backend": {"type": "matlab_mcp",
                                       "options": {"env_hash": env["env_hash"]}},
                           "runs": 80, "seed": 3}})
            st = await wait_job(c, job["job_id"])
            assert st["state"] == "succeeded", st
            result = await ok(c, "niyamic_ai_job_result", {"job_id": job["job_id"]})
            verdicts[policy] = result["verdict"]["status"]
            digest = result["report_digest"]
            junit = await ok(c, "niyamic_ai_test_report", {"report_digest": digest})
            assert digest in junit["xml"] and "<testsuite" in junit["xml"]
            assert (await ok(c, "niyamic_ai_verify_report", {"report_digest": digest}))["verified"]
            report = await c.read_resource(f"niyamic-ai://report/{digest}")
            assert digest in report.contents[0].text
        assert verdicts == {"bms-baseline": "FAIL", "bms-tuned": "PASS"}
        manifest = await c.read_resource(f"niyamic-ai://env/{env['env_hash']}")
        assert "detected" in manifest.contents[0].text  # MATLAB release recorded
    call(server, script)


def test_refusals(service):
    server = build_server(service)
    odd, specs, cell = docs()

    async def script(c):
        assert "Extra inputs" in await refused(
            c, "niyamic_ai_plan", {"max_failure_prob": 0.01, "shell": "id"})
        assert "bundled pack" in await refused(
            c, "niyamic_ai_validate", {"odd": {**odd, "ontology": "../../etc/onto.yaml"}})
        v = await ok(c, "niyamic_ai_validate", {"odd": odd, "specs": specs})
        odd_id, specs_id = v["odd"]["odd_id"], v["specs"]["specs_id"]
        await ok(c, "niyamic_ai_approve_odd",
                 {"odd_id": odd_id, "approval_token": approval_token(odd_id, odd)})
        env = await ok(c, "niyamic_ai_build_environment",
                       {"odd_id": odd_id, "options": {"cell": cell}})
        base = {"odd_id": odd_id, "specs_id": specs_id, "policy": "bms-tuned",
                "config": {"backend": {"type": "matlab_mcp",
                                       "options": {"env_hash": env["env_hash"]}}}}
        for policy in ("policy.py:tuned", "../evil.py:x", "os:system"):
            assert "not in policies.yaml" in await refused(c, "niyamic_ai_run",
                                                           {**base, "policy": policy})
        for options in ({"env_hash": env["env_hash"], "server_command": "sh -c id"},
                        {"env_hash": env["env_hash"], "work_dir": "/"},
                        {"env_hash": env["env_hash"], "batch_size": ["x"]}):
            args = {**base, "config": {"backend": {"type": "matlab_mcp", "options": options}}}
            assert "error" in (await refused(c, "niyamic_ai_run", args)).lower()
        bad_backend = {**base, "config": {"backend": {"type": "mymodule:Backend"}}}
        assert await refused(c, "niyamic_ai_run", bad_backend)
        assert "16-character" in await refused(c, "niyamic_ai_job_status", {"job_id": "../x"})
        assert "64 hex" in await refused(c, "niyamic_ai_verify_report", {"report_digest": "../r"})
    call(server, script)


def test_logging_is_redacted(service, caplog):
    server = build_server(service)
    secret = "sk-ant-api03-" + "y" * 40

    async def script(c):
        await refused(c, "niyamic_ai_approve_odd",
                      {"odd_id": "0123456789abcdef", "approval_token": "va1-" + "1" * 40})
        await c.call_tool("niyamic_ai_ontology_resolve", {"phrases": [secret]})
    with caplog.at_level(logging.INFO, logger="niyamic_ai.mcp"):
        call(server, script)
    text = caplog.text
    assert "tool niyamic_ai_approve_odd" in text and "va1-" + "1" * 40 not in text
    assert secret not in text


def test_static_token_verifier(monkeypatch):
    from niyamic_ai.mcp.auth import StaticTokenVerifier

    token = "t" * 40
    monkeypatch.setenv("NIYAMIC_AI_MCP_TOKEN", token)
    v = StaticTokenVerifier()
    assert anyio.run(v.verify_token, token).client_id == "niyamic-ai-static-token"
    assert anyio.run(v.verify_token, token + "x") is None
    with pytest.raises(ValueError, match="at least"):
        StaticTokenVerifier("short")


def test_entra_verifier_checks_claims():
    jwt = pytest.importorskip("jwt")
    from cryptography.hazmat.primitives.asymmetric import rsa

    from niyamic_ai.mcp.auth import EntraTokenVerifier

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class Keys:
        def get_signing_key_from_jwt(self, token):
            return type("K", (), {"key": key.public_key()})()

    tenant, aud = "tenant-1", "api://niyamic_ai"
    v = EntraTokenVerifier(tenant, aud, required_roles=["Niyamic-ai.Run"], jwks_client=Keys())
    now = int(time.time())

    def token(**over):
        claims = {"iss": f"https://login.microsoftonline.com/{tenant}/v2.0", "aud": aud,
                  "iat": now, "exp": now + 600, "roles": ["Niyamic-ai.Run"], "azp": "foundry",
                  "sub": "agent"}
        claims.update(over)
        return jwt.encode(claims, key, algorithm="RS256")

    assert anyio.run(v.verify_token, token()).scopes == ["Niyamic-ai.Run"]
    assert anyio.run(v.verify_token, token(roles=["Other"])) is None
    assert anyio.run(v.verify_token, token(aud="api://other")) is None
    assert anyio.run(v.verify_token, token(iss="https://evil/v2.0")) is None
    assert anyio.run(v.verify_token, token(exp=now - 10)) is None
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode({"iss": f"https://login.microsoftonline.com/{tenant}/v2.0",
                         "aud": aud, "iat": now, "exp": now + 600, "roles": ["Niyamic-ai.Run"]},
                        other, algorithm="RS256")
    assert anyio.run(v.verify_token, forged) is None


def test_http_refuses_public_bind_without_auth(tmp_path):
    from niyamic_ai.mcp.options import make_parser
    from niyamic_ai.mcp.server import serve

    args = make_parser().parse_args(["--transport", "http", "--host", "0.0.0.0", "--auth",
                                     "none", "--root", str(tmp_path)])
    assert serve(args) == 2
