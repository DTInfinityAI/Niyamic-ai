# SPDX-License-Identifier: Apache-2.0
"""Post Niyam verdicts and signals as Langfuse scores.

Scores per decision:
  ``niyam.<rule>``          NUMERIC robustness margin (if known)
  ``niyam.<rule>.verdict``  CATEGORICAL satisfied / violated / pending
  ``niyam.signal.<name>``   NUMERIC signal value (optional)
  ``niyam.action``          CATEGORICAL allow / alert / rewrite / block / handoff

Langfuse credentials come from the usual ``LANGFUSE_PUBLIC_KEY``,
``LANGFUSE_SECRET_KEY`` and ``LANGFUSE_HOST`` environment variables (or a client you
pass in). Payloads are redacted before they leave the process.
"""

from __future__ import annotations

from typing import Any

from niyam.exporters.base import Exporter, decision_payload
from niyam.guard import Decision
from niyam.redact import redact_obj


class LangfuseExporter(Exporter):
    def __init__(self, client: Any | None = None, trace_id: str | None = None,
                 include_signals: bool = True) -> None:
        if client is None:
            try:
                from langfuse import Langfuse
            except ImportError as e:  # pragma: no cover - optional dependency
                raise ImportError("pip install 'niyam-ai[langfuse]'") from e
            client = Langfuse()
        self.client = client
        self.trace_id = trace_id
        self.include_signals = include_signals

    def export(self, decision: Decision, conversation_id: str) -> None:
        p = redact_obj(decision_payload(decision, conversation_id))
        trace_id = self.trace_id
        meta = {"turn_index": p["turn_index"], "kind": p["kind"],
                "record_hash": p["record_hash"], "conversation_id": conversation_id}

        def score(name: str, value, data_type: str, comment: str | None = None) -> None:
            kw = {"name": name, "value": value, "data_type": data_type, "metadata": meta,
                  "session_id": conversation_id}
            if trace_id:
                kw["trace_id"] = trace_id
            if comment:
                kw["comment"] = comment
            self.client.create_score(**kw)

        fired = {f["rule"]: f for f in p["fired"]}
        for rid, v in p["verdicts"].items():
            if v["margin"] is not None:
                score(f"niyam.{rid}", float(v["margin"]), "NUMERIC")
            comment = fired[rid]["remedy"] if rid in fired else None
            score(f"niyam.{rid}.verdict", v["verdict"], "CATEGORICAL", comment)
        if self.include_signals:
            for name, value in p["signals"].items():
                score(f"niyam.signal.{name}", float(value), "NUMERIC")
        score("niyam.action", p["action"], "CATEGORICAL")

    def flush(self) -> None:
        self.client.flush()
