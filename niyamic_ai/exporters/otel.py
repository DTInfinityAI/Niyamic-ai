# SPDX-License-Identifier: Apache-2.0
"""Attach Niyamic-ai decisions to the current OpenTelemetry span."""

from __future__ import annotations

from niyamic_ai.exporters.base import Exporter, decision_payload
from niyamic_ai.guard import Decision
from niyamic_ai.redact import redact_obj


class OTelExporter(Exporter):
    def __init__(self, tracer_name: str = "niyamic_ai") -> None:
        try:
            from opentelemetry import trace
        except ImportError as e:  # pragma: no cover - optional dependency
            raise ImportError("pip install opentelemetry-api") from e
        self._trace = trace

    def export(self, decision: Decision, conversation_id: str) -> None:
        p = redact_obj(decision_payload(decision, conversation_id))
        span = self._trace.get_current_span()
        attrs = {
            "niyamic_ai.conversation_id": conversation_id,
            "niyamic_ai.turn_index": p["turn_index"],
            "niyamic_ai.kind": p["kind"],
            "niyamic_ai.action": p["action"],
            "niyamic_ai.fired": [f["rule"] for f in p["fired"]],
        }
        for rid, v in p["verdicts"].items():
            attrs[f"niyamic_ai.rule.{rid}.verdict"] = v["verdict"]
            if v["margin"] is not None:
                attrs[f"niyamic_ai.rule.{rid}.margin"] = float(v["margin"])
        span.add_event("niyamic_ai.decision", attributes=attrs)
        if p["fired"]:
            span.set_attribute("niyamic_ai.violations", len(p["fired"]))
