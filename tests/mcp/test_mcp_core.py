# SPDX-License-Identifier: Apache-2.0
"""Workspace, approval tokens and the job store: no MCP SDK needed."""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

import pytest
import yaml

from niyamic_ai.mcp.approval import approval_token, approve_document, check_token
from niyamic_ai.mcp.jobs import JobRunner, JobStore
from niyamic_ai.mcp.workspace import Workspace, WorkspaceError
from niyamic_ai.secrets import SecretError

KEY = "approval-key-for-tests-0123456789"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("NIYAMIC_AI_APPROVAL_KEY", KEY)


def test_token_round_trip(key, odd_doc):
    token = approval_token("0123456789abcdef", odd_doc)
    assert token.startswith("va1-")
    assert check_token("0123456789abcdef", odd_doc, token)
    assert not check_token("fedcba9876543210", odd_doc, token)  # other id
    changed = {**odd_doc, "version": "2.0"}
    assert not check_token("0123456789abcdef", changed, token)  # other content
    assert not check_token("0123456789abcdef", odd_doc, token[:-1] + "0")
    assert not check_token("0123456789abcdef", odd_doc, None)


def test_token_needs_secret(monkeypatch, odd_doc):
    monkeypatch.delenv("NIYAMIC_AI_APPROVAL_KEY", raising=False)
    monkeypatch.setenv("NIYAMIC_AI_SECRETS_FILE", "/nonexistent")
    with pytest.raises(SecretError, match="NIYAMIC_AI_APPROVAL_KEY"):
        approval_token("0123456789abcdef", odd_doc)


def test_approve_document_marks_drafts(odd_doc):
    odd_doc["parameters"][0]["provenance"] = {"source": "llm", "approved": False}
    out = approve_document(odd_doc, "alice", "2026-01-01T00:00:00+00:00")
    prov = out["parameters"][0]["provenance"]
    assert prov["approved"] is True and "alice" in prov["note"]
    assert "provenance" not in out["parameters"][1]
    assert odd_doc["parameters"][0]["provenance"]["approved"] is False  # input untouched


def test_workspace_ids_and_allowlist(tmp_path, odd_doc):
    ws = Workspace(tmp_path)
    odd_id = ws.put_odd(odd_doc)
    assert ws.put_odd(odd_doc) == odd_id and len(odd_id) == 16
    assert ws.get_odd(odd_id) == odd_doc
    for bad in ("../../etc/passwd", "ABC", "0123456789abcdeg", ""):
        with pytest.raises(WorkspaceError):
            ws.get_odd(bad)
    assert ws.policies() == {}
    (tmp_path / "policies.yaml").write_text(yaml.safe_dump(
        {"policies": {"nav": {"factory": "pol.py:make", "args": {"k": 1}, "version": "2"}}}))
    entry = ws.policy("nav")
    assert entry.factory == f"{(tmp_path / 'pol.py').resolve()}:make" and entry.args == {"k": 1}
    with pytest.raises(WorkspaceError, match="not in policies.yaml"):
        ws.policy("pol.py:make")


def test_jobs_survive_restart(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite")
    job = store.create("run", {"x": 1}, "h", total=3)
    claimed = store.claim()
    assert claimed.id == job.id and claimed.state == "running"
    # The server dies here. A new one re-queues the job and runs it.
    store2 = JobStore(tmp_path / "jobs.sqlite")
    done = threading.Event()

    def handler(j, progress):
        progress(3, 3)
        done.set()
        return {"result": {"ok": True}, "report_digest": "d" * 64, "report_path": "r.json"}

    runner = JobRunner(store2, handler, poll_interval=0.01)
    runner.start()
    assert done.wait(5)
    for _ in range(100):
        if store2.get(job.id).state == "succeeded":
            break
        time.sleep(0.02)
    runner.stop()
    final = store2.get(job.id)
    assert final.state == "succeeded" and final.attempts == 2 and final.result == {"ok": True}
    assert store2.by_digest("d" * 64).id == job.id


def test_job_errors_are_redacted(tmp_path, monkeypatch):
    secret = "sk-ant-api03-" + "x" * 40
    store = JobStore(tmp_path / "jobs.sqlite")
    job = store.create("run", {}, "h")

    def handler(j, progress):
        raise RuntimeError(f"backend said {secret}")

    JobRunner(store, handler).run_one(store.claim())
    failed = store.get(job.id)
    assert failed.state == "failed" and secret not in failed.error and "REDACTED" in failed.error


def test_create_reports_queued_even_if_a_runner_claims_the_job_at_once(tmp_path, monkeypatch):
    """A runner may claim a job the moment it is committed; create() still reports "queued"."""
    store = JobStore(tmp_path / "jobs.sqlite")
    original, claimed = store._conn, [False]

    @contextmanager
    def conn_then_claim():
        with original() as db:
            yield db
        if not claimed[0]:  # as soon as the lock is released, a runner takes the job
            claimed[0] = True
            store.claim()

    monkeypatch.setattr(store, "_conn", conn_then_claim)
    job = store.create("run", {}, "h")
    assert job.state == "queued"
    assert store.get(job.id).state == "running"


def test_concurrency_limit(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite")
    for i in range(4):
        store.create("run", {"i": i}, "h")
    running, peak, lock = [0], [0], threading.Lock()

    def handler(j, progress):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return {}

    runner = JobRunner(store, handler, poll_interval=0.01)  # default max_concurrent=1
    runner.start()
    for _ in range(200):
        if store.count("succeeded") == 4:
            break
        time.sleep(0.02)
    runner.stop()
    assert store.count("succeeded") == 4 and peak[0] == 1
