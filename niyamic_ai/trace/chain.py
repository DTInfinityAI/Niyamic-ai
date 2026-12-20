# SPDX-License-Identifier: Apache-2.0
"""Hash chain writer, reader, verifier and replay."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

GENESIS = "0" * 64
SCHEMA = "niyamic_ai.trace/1"


class TraceError(ValueError):
    pass


def _clean(obj):
    if isinstance(obj, float) and not math.isfinite(obj):
        return "nan" if math.isnan(obj) else ("inf" if obj > 0 else "-inf")
    if isinstance(obj, Mapping):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def canonical(obj) -> bytes:
    """Canonical JSON: sorted keys, no spaces, UTF-8, non-finite floats as strings."""
    return json.dumps(_clean(obj), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def record_hash(record: Mapping) -> str:
    body = {k: v for k, v in record.items() if k not in ("hash", "mac")}
    return hashlib.sha256(canonical(body)).hexdigest()


def _mac(key: bytes, h: str) -> str:
    return hmac.new(key, h.encode(), hashlib.sha256).hexdigest()


def _key(key: bytes | str | None, env: str = "NIYAMIC_AI_TRACE_KEY") -> bytes | None:
    if key is None:
        key = os.environ.get(env)
    if key is None or key == "":
        return None
    return key.encode() if isinstance(key, str) else key


class TraceWriter:
    """Append records to a trace file, continuing an existing chain if present."""

    def __init__(self, path: str | Path, key: bytes | str | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._key = _key(key)
        self._lock = threading.Lock()
        self.seq = 0
        self.last = GENESIS
        if self.path.exists() and self.path.stat().st_size:
            res = verify_trace(self.path, key=self._key, require_mac=False)
            if not res.ok:
                raise TraceError(f"refusing to append to a broken trace: {res.errors[0]}")
            self.seq, self.last = res.count, res.head

    def append(self, kind: str, payload: Mapping, ts: str | None = None) -> dict:
        with self._lock:
            rec = {
                "schema": SCHEMA,
                "seq": self.seq,
                "prev": self.last,
                "kind": kind,
                "ts": ts,
                "data": _clean(dict(payload)),
            }
            rec["hash"] = record_hash(rec)
            if self._key:
                rec["mac"] = _mac(self._key, rec["hash"])
            with self.path.open("ab") as f:
                f.write(canonical(rec) + b"\n")
                f.flush()
                os.fsync(f.fileno())
            self.seq += 1
            self.last = rec["hash"]
            return rec


class TraceReader:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def __iter__(self):
        with self.path.open("rb") as f:
            for n, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as e:
                    raise TraceError(f"line {n}: not JSON ({e.msg})") from e


def read_trace(path: str | Path) -> list[dict]:
    return list(TraceReader(path))


def is_trace(path: str | Path) -> bool:
    """True if the file's first non-empty line looks like a Niyamic-ai trace record."""
    try:
        with Path(path).open("rb") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    return isinstance(rec, dict) and rec.get("schema", "").startswith(
                        "niyamic_ai.trace/")
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return False
    return False


@dataclass
class VerifyResult:
    count: int = 0
    head: str = GENESIS
    macs_checked: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def verify_trace(path: str | Path, key: bytes | str | None = None,
                 require_mac: bool | None = None) -> VerifyResult:
    """Check every record's hash, the links between records and (with a key) MACs.

    ``require_mac`` defaults to True when a key is available."""
    k = _key(key)
    if require_mac is None:
        require_mac = k is not None
    res = VerifyResult()
    prev = GENESIS
    try:
        records = read_trace(path)
    except TraceError as e:
        res.errors.append(str(e))
        return res
    for i, rec in enumerate(records):
        where = f"record {i}"
        schema = str(rec.get("schema", "")) if isinstance(rec, dict) else ""
        if not isinstance(rec, dict) or not schema.startswith("niyamic_ai.trace/"):
            res.errors.append(f"{where}: not a trace record")
            break
        if rec.get("seq") != i:
            res.errors.append(f"{where}: seq is {rec.get('seq')!r}, expected {i} "
                              "(record inserted, deleted or reordered)")
            break
        if rec.get("prev") != prev:
            res.errors.append(f"{where}: prev does not match the previous record's hash")
            break
        h = record_hash(rec)
        if rec.get("hash") != h:
            res.errors.append(f"{where}: content does not match its hash (record edited)")
            break
        if k is not None and "mac" in rec:
            if not hmac.compare_digest(str(rec["mac"]), _mac(k, h)):
                res.errors.append(f"{where}: MAC does not match (wrong key or forged)")
                break
            res.macs_checked += 1
        elif require_mac:
            res.errors.append(f"{where}: no MAC, but a key was given")
            break
        prev = h
        res.count = i + 1
        res.head = h
    return res


def replay(records: Iterable[Mapping], pack) -> list[str]:
    """Re-run recorded signals through a :class:`niyamic_ai.rules.RulePack`.

    Returns a list of mismatches between recorded and recomputed verdicts, per
    conversation. Draft records are checked with ``peek`` and do not advance."""
    from niyamic_ai.core.monitor import MonitorError

    monitors: dict[str, Any] = {}
    problems: list[str] = []
    for rec in records:
        data = rec.get("data", {})
        kind = rec.get("kind")
        if kind not in ("turn", "draft", "finish"):
            continue
        cid = data.get("conversation_id", "")
        mon = monitors.setdefault(cid, pack.monitor())
        try:
            if kind == "finish":
                states = mon.finish()
            else:
                fn = mon.push if kind == "turn" else mon.peek
                states = fn(data["signals"], data.get("t"))
        except (MonitorError, KeyError) as e:
            problems.append(f"seq {rec.get('seq')}: cannot replay: {e}")
            continue
        for v in data.get("verdicts", []):
            st = states.get(v["rule"])
            if st is None:
                problems.append(f"seq {rec.get('seq')}: rule {v['rule']!r} is not in the pack")
            elif st.verdict != v["verdict"]:
                problems.append(
                    f"seq {rec.get('seq')}: {v['rule']} recorded {v['verdict']}, "
                    f"replay gives {st.verdict}")
    return problems
