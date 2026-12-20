# SPDX-License-Identifier: Apache-2.0
"""Run an evaluation from a loaded run config: the single path behind ``niyamic-ai run``,
``niyamic-ai test`` and the MCP server's jobs, so every entry point produces the same verdict."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from niyamic_ai.config import RunConfig
from niyamic_ai.harness import EvaluationResult, evaluate
from niyamic_ai.ledger import sign_report, write_report


@dataclass
class RunOutcome:
    result: EvaluationResult
    report: dict[str, Any]
    report_path: Path
    trace_dir: Path | None = None


def execute(
    cfg: RunConfig,
    *,
    output: Path | None = None,
    keep_traces: bool | str | None = None,
    extra_inputs: dict[str, Any] | None = None,
    sign: tuple[str, Any] | None = None,
    progress: Callable[[int, int], None] | None = None,
    store_path: str | None = None,
) -> RunOutcome:
    """Evaluate ``cfg``, sign the report if ``sign = (method, key)``, and write it."""
    inputs: dict[str, Any] = {"config": cfg.raw, "file_sha256": cfg.file_hashes}
    for key in ("policy_name", "policy_version"):
        if cfg.raw.get(key):
            inputs[key] = cfg.raw[key]
    inputs.update(extra_inputs or {})
    store = None
    if store_path:
        from niyamic_ai.store import open_store

        store = open_store(store_path)
    result = evaluate(
        cfg.odd, cfg.specs, cfg.backend, cfg.policy, cfg.sampler, cfg.runs, cfg.verdict,
        batch_size=cfg.batch_size,
        keep_traces=cfg.keep_traces if keep_traces is None else keep_traces,
        inputs=inputs, progress=progress, fingerprint=cfg.fingerprint,
        trace_sink=store.put_trace if store else None,
    )
    if store is not None:
        store.flush()  # traces are on disk before the report that points at them
    report = result.report
    if sign is not None:
        sign_report(report, sign[0], sign[1])
    path = Path(output) if output else cfg.output
    write_report(report, path)
    trace_dir = None
    if result.traces:
        trace_dir = path.parent / (path.name.split(".")[0] + "_traces")
        trace_dir.mkdir(parents=True, exist_ok=True)
        for run_id, trace in result.traces.items():
            (trace_dir / f"{run_id}.json").write_text(json.dumps(trace), "utf-8")
    if store is not None:
        with store:
            store.index([path])
    return RunOutcome(result=result, report=report, report_path=path, trace_dir=trace_dir)
