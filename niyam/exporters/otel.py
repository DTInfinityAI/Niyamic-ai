# SPDX-License-Identifier: Apache-2.0
"""Attach Niyam decisions to the current OpenTelemetry span."""

from __future__ import annotations

from niyam.exporters.base import Exporter, decision_payload
from niyam.guard import Decision
from niyam.redact import redact_obj


class OTelExporter(Exporter):
    def __init__(self, tracer_name: str = "niyam") -> None:
        try:
            from opentelemetry import trace
        except ImportError as e:  # pragma: no cover - optional dependency
            raise ImportError("pip install opentelemetry-api") from e
        self._trace = trace

    def export(self, decision: Decision, conversation_id: str) -> None:
        p = redact_obj(decision_payload(decision, conversation_id))
        span = self._trace.get_current_span()
        attrs = {
            "niyam.conversation_id": conversation_id,
            "niyam.turn_index": p["turn_index"],
            "niyam.kind": p["kind"],
            "niyam.action": p["action"],
            "niyam.fired": [f["rule"] for f in p["fired"]],
        }
        for rid, v in p["verdicts"].items():
            attrs[f"niyam.rule.{rid}.verdict"] = v["verdict"]
            if v["margin"] is not None:
                attrs[f"niyam.rule.{rid}.margin"] = float(v["margin"])
        span.add_event("niyam.decision", attributes=attrs)
        if p["fired"]:
            span.set_attribute("niyam.violations", len(p["fired"]))
