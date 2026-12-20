# SPDX-License-Identifier: Apache-2.0
"""Asynchronous evaluation jobs, persisted in SQLite so they survive server restarts.

MCP clients such as Microsoft Foundry give a non-streaming tool call about 50 seconds, and
an evaluation on a MATLAB model takes minutes. ``niyamic_ai_run`` therefore only queues a job and
returns its id; worker threads run it with the same harness as ``niyamic-ai run``, and clients poll
``niyamic_ai_job_status`` and ``niyamic_ai_job_result``.

States: ``queued`` → ``running`` → ``succeeded`` | ``failed``. A job left ``running`` by a
server that stopped is queued again on the next start (runs are seeded, so the re-run is
the same evaluation).
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from niyamic_ai.secrets import redact

log = logging.getLogger("niyamic_ai.mcp.jobs")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    inputs TEXT NOT NULL,
    inputs_sha256 TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    started REAL,
    finished REAL,
    done INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    report_path TEXT,
    report_digest TEXT,
    result TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, created);
CREATE INDEX IF NOT EXISTS jobs_digest ON jobs(report_digest);
"""

STATES = ("queued", "running", "succeeded", "failed")


@dataclass
class Job:
    id: str
    kind: str
    inputs: dict[str, Any]
    inputs_sha256: str
    state: str
    attempts: int
    created: float
    started: float | None
    finished: float | None
    done: int
    total: int
    report_path: str | None
    report_digest: str | None
    result: dict[str, Any] | None
    error: str | None

    def status(self) -> dict[str, Any]:
        out: dict[str, Any] = {"job_id": self.id, "kind": self.kind, "state": self.state,
                               "progress": {"done": self.done, "total": self.total},
                               "created": self.created, "started": self.started,
                               "finished": self.finished, "attempts": self.attempts}
        if self.error:
            out["error"] = self.error
        if self.report_digest:
            out["report_digest"] = self.report_digest
        return out


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(path.resolve()), threading.RLock())


class JobStore:
    """The job table. One connection per call.

    Access is also serialised inside the process, so the database stays consistent on file
    systems whose locks SQLite cannot rely on, such as Azure Files over SMB mounted with
    ``nobrl``. That makes one server process safe there. Several processes or replicas sharing
    one database are not.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        with _lock_for(self.path):
            db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            db.row_factory = sqlite3.Row
            try:
                yield db
            finally:
                db.close()

    @staticmethod
    def _job(row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"], kind=row["kind"], inputs=json.loads(row["inputs"]),
            inputs_sha256=row["inputs_sha256"], state=row["state"], attempts=row["attempts"],
            created=row["created"], started=row["started"], finished=row["finished"],
            done=row["done"], total=row["total"], report_path=row["report_path"],
            report_digest=row["report_digest"],
            result=json.loads(row["result"]) if row["result"] else None, error=row["error"])

    def create(self, kind: str, inputs: dict[str, Any], inputs_sha256: str,
               total: int = 0) -> Job:
        job_id = uuid.uuid4().hex[:16]
        # Read the row back under the same lock: a runner could otherwise claim the job
        # between the insert and the read, and the caller would see it as "running".
        with self._conn() as db:
            db.execute("INSERT INTO jobs (id, kind, inputs, inputs_sha256, state, created, total)"
                       " VALUES (?, ?, ?, ?, 'queued', ?, ?)",
                       (job_id, kind, json.dumps(inputs), inputs_sha256, time.time(), total))
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job(row)

    def get(self, job_id: str) -> Job:
        with self._conn() as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return self._job(row)

    def by_digest(self, digest: str) -> Job | None:
        with self._conn() as db:
            row = db.execute("SELECT * FROM jobs WHERE report_digest = ? ORDER BY finished DESC",
                             (digest,)).fetchone()
        return self._job(row) if row else None

    def claim(self) -> Job | None:
        """Atomically move the oldest queued job to ``running``."""
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM jobs WHERE state = 'queued' ORDER BY created LIMIT 1"
                             ).fetchone()
            if row is None:
                db.execute("COMMIT")
                return None
            db.execute("UPDATE jobs SET state = 'running', started = ?, attempts = attempts + 1"
                       " WHERE id = ?", (time.time(), row["id"]))
            db.execute("COMMIT")
        return self.get(row["id"])

    def progress(self, job_id: str, done: int, total: int) -> None:
        with self._conn() as db:
            db.execute("UPDATE jobs SET done = ?, total = ? WHERE id = ?", (done, total, job_id))

    def finish(self, job_id: str, *, result: dict[str, Any] | None = None,
               report_path: str | None = None, report_digest: str | None = None,
               error: str | None = None) -> None:
        state = "failed" if error else "succeeded"
        with self._conn() as db:
            db.execute("UPDATE jobs SET state = ?, finished = ?, result = ?, report_path = ?,"
                       " report_digest = ?, error = ? WHERE id = ?",
                       (state, time.time(), json.dumps(result) if result is not None else None,
                        report_path, report_digest, error, job_id))

    def list(self, limit: int = 100) -> list[Job]:
        """The most recent jobs, newest first."""
        with self._conn() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT ?",
                              (int(limit),)).fetchall()
        return [self._job(r) for r in rows]

    def requeue_interrupted(self) -> int:
        """Queue again every job a stopped server left ``running``."""
        with self._conn() as db:
            cur = db.execute("UPDATE jobs SET state = 'queued', started = NULL, done = 0"
                             " WHERE state = 'running'")
            return cur.rowcount

    def count(self, *states: str) -> int:
        marks = ",".join("?" for _ in states)
        with self._conn() as db:
            return db.execute(f"SELECT COUNT(*) FROM jobs WHERE state IN ({marks})",
                              states).fetchone()[0]


Handler = Callable[[Job, Callable[[int, int], None]], dict[str, Any]]


class JobRunner:
    """Worker threads that execute queued jobs with ``handler(job, progress)``.

    The handler returns ``{"result": ..., "report_path": ..., "report_digest": ...}``.
    ``max_concurrent`` defaults to 1: a MATLAB licence usually allows one session.
    """

    def __init__(self, store: JobStore, handler: Handler, *, max_concurrent: int = 1,
                 poll_interval: float = 0.2):
        self.store = store
        self.handler = handler
        self.max_concurrent = max(1, int(max_concurrent))
        self.poll_interval = poll_interval
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        requeued = self.store.requeue_interrupted()
        if requeued:
            log.info("re-queued %d job(s) interrupted by a restart", requeued)
        for i in range(self.max_concurrent):
            t = threading.Thread(target=self._loop, name=f"niyamic-ai-job-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def notify(self) -> None:
        self._wake.set()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        for t in self._threads:
            t.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self.store.claim()
            if job is None:
                self._wake.wait(self.poll_interval)
                self._wake.clear()
                continue
            self.run_one(job)

    def run_one(self, job: Job) -> None:
        log.info("job %s (%s) started", job.id, job.kind)
        try:
            out = self.handler(job, lambda d, t: self.store.progress(job.id, d, t))
            self.store.finish(job.id, result=out.get("result"),
                              report_path=out.get("report_path"),
                              report_digest=out.get("report_digest"))
            log.info("job %s succeeded", job.id)
        except Exception as exc:  # a failed job is reported, never raised into the server
            detail = redact(f"{type(exc).__name__}: {exc}")
            log.warning("job %s failed: %s", job.id, detail)
            log.debug("%s", redact(traceback.format_exc()))
            self.store.finish(job.id, error=detail)
