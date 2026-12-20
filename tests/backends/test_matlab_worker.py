# SPDX-License-Identifier: Apache-2.0
"""Hosting option (b): Niyamic-ai reaches MATLAB through a Niyamic-ai MATLAB worker over HTTP(S)."""
from __future__ import annotations

import copy
import json
import shlex
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml

pytest.importorskip("mcp.server.mcpserver")

from starlette.testclient import TestClient  # noqa: E402

from niyamic_ai.backends.matlab_mcp.executor import (  # noqa: E402
    LocalExecutor,
    RemoteExecutor,
    bundle_payload,
)
from niyamic_ai.backends.matlab_mcp.worker import Worker, create_app  # noqa: E402
from niyamic_ai.config import load_run_config  # noqa: E402
from niyamic_ai.envbuild import build_for_odd  # noqa: E402
from niyamic_ai.mcp.auth import StaticTokenVerifier  # noqa: E402
from niyamic_ai.odd import load_odd  # noqa: E402
from niyamic_ai.runner import execute  # noqa: E402

FAKE = Path(__file__).resolve().parents[1] / "fakes" / "matlab_mcp_server.py"
BATTERY = Path(__file__).resolve().parents[2] / "examples" / "battery_bms"
TOKEN = "worker-token-for-tests-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def fake_command() -> list[str]:
    return shlex.split(f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE))}")


@pytest.fixture
def worker(tmp_path):
    w = Worker(LocalExecutor(fake_command(), work_dir=tmp_path / "work"), tmp_path / "envs")
    w.start()
    yield w
    w.close()


@pytest.fixture
def client(worker):
    return TestClient(create_app(worker, StaticTokenVerifier(TOKEN)))


@pytest.fixture
def bundle(tmp_path):
    return build_for_odd(load_odd(BATTERY / "odd.yaml"), {"cell": "cell.yaml"},
                         tmp_path / "caller-envs", base_dir=BATTERY)


def scenario(key="s00000", **inputs):
    base = {"ambient_temp_C": 20.0, "cooling_condition": "nominal", "initial_soc": 0.5,
            "state_of_health": 0.9, "cell_resistance_spread": 0.1,
            "cell_capacity_spread": 0.05, "load_profile": "pulsed", "c_rate_demand": 0.2,
            "sensor_voltage_noise_mV": 5.0, "sensor_temp_bias_C": 1.0,
            "sensor_dropout_rate": 0.1}
    ctrl = {"cc_c_rate": 0.7, "cv_voltage": 4.05, "cv_gain": 0.5, "derate_start_c": 35.0,
            "derate_end_c": 45.0, "cold_limit_c": 10.0, "cold_c_rate": 0.08, "soc_stop": 0.95}
    return {"id": key, "seed": 7, "inputs": {**base, **inputs}, "controller": ctrl}


def test_batch_and_auth(client, bundle):
    body = {"bundle": bundle_payload(bundle), "scenarios": [scenario(), scenario("s00001")],
            "parallel": False}
    assert client.post("/v1/batch", json=body).status_code == 401
    assert client.post("/v1/batch", json=body,
                       headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/health").json() == {"ok": True}
    r = client.post("/v1/batch", json=body, headers=AUTH)
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    assert res["s00000"]["ok"] and len(res["s00000"]["trace"]["v_cell"]) == 721
    info = client.post("/v1/info", headers=AUTH).json()
    assert "run_matlab_file" in info["matlab_mcp_server"]
    assert info["worker"]["templates"] == {k: v for k, v in bundle.manifest["files"].items()
                                           if k.endswith(".m")}
    tests = client.post("/v1/model-tests", json={"bundle": bundle_payload(bundle)},
                        headers=AUTH).json()
    assert tests["passed"] is True


@pytest.mark.parametrize("mutate, message", [
    (lambda b: b["bundle"]["files"].__setitem__("niyamic_ai_ecm_simulate.m", "0" * 64),
     "differs from this worker's template"),
    (lambda b: b["bundle"]["params"]["cell"].__setitem__("q_nom_ah", 6.0),
     "does not match its recorded hash"),
    (lambda b: b["bundle"]["params"].__setitem__("code", "system('id')"), "unknown params"),
    (lambda b: b["bundle"].__setitem__("template_version", "0"), "template version"),
    (lambda b: b["scenarios"][0]["inputs"].__setitem__("load_profile", "'); system('id"),
     "load_profile must be one of"),
    (lambda b: b["scenarios"][0]["inputs"].__setitem__("c_rate_demand", "1; unix('id')"),
     "finite number"),
    (lambda b: b["scenarios"][0].__setitem__("id", "../../x"), "look like s00000"),
    (lambda b: b["scenarios"][0].__setitem__("script", "x.m"), "exactly id, seed"),
    (lambda b: b.__setitem__("script_path", "/tmp/x.m"), "exactly bundle, scenarios"),
    (lambda b: b["scenarios"][0]["controller"].__setitem__("cv_voltage", float("nan")),
     "finite number"),
])
def test_worker_rejects_anything_but_data(client, bundle, mutate, message):
    body = {"bundle": bundle_payload(bundle), "scenarios": [scenario()], "parallel": False}
    body = copy.deepcopy(body)
    mutate(body)
    r = client.post("/v1/batch", content=json.dumps(body),  # json.dumps lets NaN through
                    headers={**AUTH, "content-type": "application/json"})
    assert r.status_code == 400 and message in r.json()["error"], r.text


def test_worker_rebuilds_from_its_own_templates(worker, bundle):
    rebuilt = worker.materialize(bundle_payload(bundle))
    assert rebuilt.manifest["files"] == bundle.manifest["files"]
    for name in ("niyamic_ai_ecm_simulate.m", "niyamic_ai_run_batch.m"):
        assert rebuilt.file(name).read_bytes() == bundle.file(name).read_bytes()


def test_remote_url_rules():
    with pytest.raises(ValueError, match="https"):
        RemoteExecutor("http://10.0.2.4:8766")
    with pytest.raises(ValueError, match="worker_scope"):
        RemoteExecutor("https://worker.internal", auth="entra")
    RemoteExecutor("https://worker.internal")
    RemoteExecutor("http://127.0.0.1:8766")


def test_worker_refuses_plain_http_off_loopback(monkeypatch):
    from niyamic_ai.backends.matlab_mcp.worker import main

    monkeypatch.setenv("NIYAMIC_AI_WORKER_TOKEN", TOKEN)
    assert main(["--host", "0.0.0.0"]) == 2


@pytest.fixture
def live_worker(worker, monkeypatch):
    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(worker, StaticTokenVerifier(TOKEN)),
                                           host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    monkeypatch.delenv("NIYAMIC_AI_MATLAB_MCP", raising=False)
    monkeypatch.setenv("NIYAMIC_AI_MATLAB_WORKER", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("NIYAMIC_AI_WORKER_TOKEN", TOKEN)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


def test_evaluation_through_worker(live_worker, battery_example):
    out = execute(load_run_config(battery_example / "run_tuned.yaml", runs=60))
    assert out.result.status == "PASS"
    cfg = out.report["inputs"]["backend_config"]
    assert cfg["executor"] == {"kind": "remote", "worker": "127.0.0.1", "auth": "token"}
    assert cfg["model_tests"]["passed"] and "R2025b" in cfg["matlab"]["detected"]
    base = execute(load_run_config(battery_example / "run.yaml", runs=20))
    assert base.result.status == "FAIL"


def test_wrong_token_fails_the_run(live_worker, battery_example, monkeypatch):
    monkeypatch.setenv("NIYAMIC_AI_WORKER_TOKEN", "x" * 40)
    with pytest.raises(RuntimeError, match="HTTP 401"):
        execute(load_run_config(battery_example / "run_tuned.yaml", runs=5))


def test_mcp_server_uses_worker(live_worker, tmp_path, monkeypatch):
    import shutil

    from niyamic_ai.mcp.approval import approval_token
    from niyamic_ai.mcp.models import EnvOptionsInput, RunConfigInput
    from niyamic_ai.mcp.service import NiyamicAiService
    from niyamic_ai.mcp.workspace import Workspace

    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", "approval-key-for-tests-0123456789")
    shutil.copy(BATTERY / "policy.py", tmp_path / "policy.py")
    (tmp_path / "policies.yaml").write_text(yaml.safe_dump(
        {"policies": {"bms-tuned": {"factory": "policy.py:tuned"}}}))
    svc = NiyamicAiService(Workspace(tmp_path))
    try:
        odd = yaml.safe_load((BATTERY / "odd.yaml").read_text())
        specs = yaml.safe_load((BATTERY / "specs.yaml").read_text())
        v = svc.validate(odd, specs)
        odd_id, specs_id = v["odd"]["odd_id"], v["specs"]["specs_id"]
        svc.approve_odd(odd_id, approval_token(odd_id, odd))
        cell = yaml.safe_load((BATTERY / "cell.yaml").read_text())["cell"]
        env = svc.build_environment(odd_id, options=EnvOptionsInput(cell=cell))
        job = svc.run(odd_id, specs_id, "bms-tuned", RunConfigInput.model_validate(
            {"backend": {"type": "matlab_mcp", "options": {"env_hash": env["env_hash"]}},
             "runs": 60}))
        for _ in range(600):
            st = svc.job_status(job["job_id"])
            if st["state"] in ("succeeded", "failed"):
                break
            time.sleep(0.1)
        assert st["state"] == "succeeded", st
        assert svc.job_result(job["job_id"])["verdict"]["status"] == "PASS"
    finally:
        svc.close()


def test_tls_worker_with_private_ca(worker, tmp_path, monkeypatch):
    """The deployment mode: HTTPS with a certificate from a private CA (worker_ca)."""
    import datetime
    import ipaddress

    import uvicorn
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "niyamic-ai-worker")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / "worker.crt", tmp_path / "worker.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        create_app(worker, StaticTokenVerifier(TOKEN)), host="127.0.0.1", port=port,
        ssl_certfile=str(cert_path), ssl_keyfile=str(key_path), log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.02)
        monkeypatch.setenv("NIYAMIC_AI_WORKER_TOKEN", TOKEN)
        url = f"https://127.0.0.1:{port}"
        info = RemoteExecutor(url, ca=str(cert_path)).start()
        assert "run_matlab_file" in info["matlab_mcp_server"]
        with pytest.raises(RuntimeError, match="unreachable"):  # untrusted certificate
            RemoteExecutor(url).start()
    finally:
        server.should_exit = True
        thread.join(10)


def test_worker_accepts_simscape_bundles(worker, tmp_path):
    simscape = build_for_odd(load_odd(BATTERY / "odd.yaml"),
                             {"cell": "cell.yaml", "model": "simscape_battery"},
                             tmp_path / "ssc-envs", base_dir=BATTERY)
    rebuilt = worker.materialize(bundle_payload(simscape))
    assert rebuilt.params["simscape"] == simscape.params["simscape"]
    payload = bundle_payload(simscape)
    payload["params"]["simscape"]["blocks"]["cell"] = "mylib/Evil"
    with pytest.raises(ValueError, match="blocks.cell"):
        worker.materialize(payload)
