# SPDX-License-Identifier: Apache-2.0
"""The web GUI's API, end to end through Starlette's test client (no browser)."""
from __future__ import annotations

import copy
import json
import shutil
import time
from pathlib import Path

import pytest
import yaml

pytest.importorskip("starlette")
pytest.importorskip("pydantic")

from starlette.testclient import TestClient  # noqa: E402

from niyamic_ai.gui.app import create_app  # noqa: E402
from niyamic_ai.mcp.approval import approval_token  # noqa: E402
from niyamic_ai.mcp.service import NiyamicAiService  # noqa: E402
from niyamic_ai.mcp.workspace import Workspace  # noqa: E402

HOME = Path(__file__).resolve().parents[2] / "examples" / "home_robot"
KEY = "approval-key-for-tests-0123456789"
TOKEN = "gui-token-for-tests-0123456789abcdef0123"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", KEY)
    monkeypatch.setenv("NIYAMIC_AI_SECRETS_FILE", str(tmp_path / "none.env"))
    shutil.copy(HOME / "policy.py", tmp_path / "policy.py")
    (tmp_path / "policies.yaml").write_text(yaml.safe_dump({"policies": {"navigator": {
        "factory": "policy.py:make_policy", "version": "2.0",
        "args": {"cruise": 0.8, "slow_radius": 2.0, "stop_radius": 0.9, "memory": 0.5}}}}))
    return tmp_path


@pytest.fixture
def service(workspace):
    svc = NiyamicAiService(Workspace(workspace))
    yield svc
    svc.close()


@pytest.fixture
def client(service):
    return TestClient(create_app(service), base_url="http://127.0.0.1")


def upload(client, name, content, **kw):
    return client.post("/api/upload", files={"file": (name, content)}, **kw)


def odd_and_specs(client):
    odd = upload(client, "odd.yaml", (HOME / "odd.yaml").read_bytes()).json()
    specs = upload(client, "specs.yaml", (HOME / "specs.yaml").read_bytes()).json()
    return odd, specs


def run_job(client, odd_id, specs_id, runs=30):
    job = client.post("/api/runs", json={
        "odd_id": odd_id, "specs_id": specs_id, "policy": "navigator",
        "config": {"backend": {"type": "sim2d"}, "runs": runs, "seed": 1,
                   "verdict": {"max_failure_prob": 0.3}}})
    assert job.status_code == 200, job.text
    job_id = job.json()["job_id"]
    for _ in range(600):
        st = client.get(f"/api/jobs/{job_id}").json()
        if st["state"] in ("succeeded", "failed"):
            break
        time.sleep(0.1)
    assert st["state"] == "succeeded", st
    return st


def test_page_and_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "<title>Niyamic-ai</title>" in r.text
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    js = client.get("/static/app.js")
    assert js.status_code == 200 and "textContent" in js.text
    assert "innerHTML" not in js.text  # everything is rendered as text
    assert client.get("/static/app.js").headers["content-security-policy"] == csp
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_token_required_when_configured(service):
    client = TestClient(create_app(service, token=TOKEN), base_url="http://127.0.0.1")
    assert client.get("/api/info").status_code == 401
    assert client.get("/api/info", headers={"Authorization": "Bearer nope"}).status_code == 401
    ok = client.get("/api/info", headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 200 and ok.json()["policies"]["navigator"]["version"] == "2.0"
    assert client.get("/").status_code == 200  # the page itself is static


def test_upload_validates_and_stores(client):
    odd, specs = odd_and_specs(client)
    assert odd["kind"] == "odd" and odd["errors"] == [] and len(odd["odd_id"]) == 16
    assert odd["approved"] is False
    assert specs["kind"] == "specs" and len(specs["specs_id"]) == 16
    listed = client.get("/api/odds").json()
    assert [o["odd_id"] for o in listed] == [odd["odd_id"]]
    assert client.get("/api/specs").json()[0]["specs"] == 3

    bad = yaml.safe_load((HOME / "odd.yaml").read_text())
    bad["parameters"][0]["range"] = [10, 1]
    r = upload(client, "bad.yaml", yaml.safe_dump(bad).encode()).json()
    assert r["errors"] and "odd_id" not in r
    assert upload(client, "x.yaml", b"just a string").status_code == 400
    assert upload(client, "x.yaml", b"a: [1, 2").status_code == 400
    assert upload(client, "x.yaml", b"name: thing").status_code == 400  # unknown kind
    assert upload(client, "x.bin", b"\xff\xfe\x00").status_code == 400
    assert upload(client, "big.yaml", b"a: " + b"x" * (3 * 2**20)).status_code == 413
    # YAML is parsed as data only: tags that construct objects are rejected.
    assert upload(client, "evil.yaml", b"!!python/object/apply:os.system ['id']").status_code == 400


def test_approve_run_view_download(client):
    odd, specs = odd_and_specs(client)
    odd_id, specs_id = odd["odd_id"], specs["specs_id"]
    refused = client.post("/api/runs", json={
        "odd_id": odd_id, "specs_id": specs_id, "policy": "navigator",
        "config": {"backend": {"type": "sim2d"}, "runs": 5}})
    assert refused.status_code == 400 and "not approved" in refused.json()["error"]
    wrong = client.post(f"/api/odds/{odd_id}/approve", json={"approval_token": "va1-" + "0" * 40})
    assert wrong.status_code == 400
    doc = client.get(f"/api/odds/{odd_id}").json()["odd"]
    ok = client.post(f"/api/odds/{odd_id}/approve",
                     json={"approval_token": approval_token(odd_id, doc)})
    assert ok.status_code == 200 and ok.json()["approved"] is True

    unknown = client.post("/api/runs", json={
        "odd_id": odd_id, "specs_id": specs_id, "policy": "policy.py:make_policy",
        "config": {"backend": {"type": "sim2d"}, "runs": 5}})
    assert unknown.status_code == 400 and "not in policies.yaml" in unknown.json()["error"]

    st = run_job(client, odd_id, specs_id)
    digest = st["report_digest"]
    reports = client.get("/api/reports").json()
    assert reports[0]["report_digest"] == digest and reports[0]["source"] == "run"
    assert reports[0]["policy"] == "navigator"
    view = client.get(f"/api/reports/{digest}").json()
    assert view["verification"]["digest_ok"] is True
    assert view["report"]["results"]["n_runs"] == 30
    assert view["summary"]["verdict"]["status"] in ("PASS", "FAIL", "INCONCLUSIVE")
    js = client.get(f"/api/reports/{digest}/download?format=json")
    assert js.status_code == 200 and json.loads(js.text)["integrity"]["body_sha256"] == digest
    assert "attachment" in js.headers["content-disposition"]
    xml = client.get(f"/api/reports/{digest}/download?format=junit")
    assert xml.status_code == 200 and "<testsuite" in xml.text
    assert client.get("/api/jobs").json()[0]["verdict"] == view["summary"]["verdict"]["status"]


def test_upload_reports_verified(client, service, tmp_path):
    odd, specs = odd_and_specs(client)
    doc = client.get(f"/api/odds/{odd['odd_id']}").json()["odd"]
    client.post(f"/api/odds/{odd['odd_id']}/approve",
                json={"approval_token": approval_token(odd["odd_id"], doc)})
    digest = run_job(client, odd["odd_id"], specs["specs_id"], runs=10)["report_digest"]
    report = json.loads(client.get(f"/api/reports/{digest}/download?format=json").text)

    other_root = tmp_path / "other"
    other_root.mkdir()
    other = NiyamicAiService(Workspace(other_root))
    try:
        c2 = TestClient(create_app(other), base_url="http://127.0.0.1")
        r = upload(c2, "report.json", json.dumps(report).encode())
        assert r.status_code == 200 and r.json()["report_digest"] == digest
        assert r.json()["verification"]["signature"] == "unsigned"
        listed = c2.get("/api/reports").json()
        assert listed[0]["source"] == "upload" and listed[0]["report_digest"] == digest
        assert c2.get(f"/api/reports/{digest}").json()["verification"]["digest_ok"]

        tampered = copy.deepcopy(report)
        tampered["results"]["verdict"]["status"] = "PASS" \
            if report["results"]["verdict"]["status"] != "PASS" else "FAIL"
        r = upload(c2, "tampered.json", json.dumps(tampered).encode())
        assert r.status_code == 422 and "do not match" in r.json()["error"]
    finally:
        other.close()


@pytest.mark.parametrize("path", [
    "/api/reports/..%2F..%2Fetc%2Fpasswd", "/api/reports/" + "g" * 64,
    "/api/odds/..%2F..%2Fx", "/api/specs/ABCDEF", "/api/jobs/..%2Fjobs",
])
def test_ids_are_validated(client, path):
    assert client.get(path).status_code in (400, 404)


def test_run_input_is_strict(client):
    r = client.post("/api/runs", json={"odd_id": "0" * 16, "specs_id": "0" * 16,
                                       "policy": "navigator", "config": {}, "script": "x"})
    assert r.status_code == 400 and "unknown fields" in r.json()["error"]
    r = client.post("/api/runs", json={"odd_id": "0" * 16, "specs_id": "0" * 16,
                                       "policy": "navigator",
                                       "config": {"backend": {"type": "mymod:Backend"}}})
    assert r.status_code == 400
    assert client.post("/api/runs", content=b"[1]",
                       headers={"content-type": "application/json"}).status_code == 400
