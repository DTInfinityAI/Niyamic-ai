# SPDX-License-Identifier: Apache-2.0
"""Exporter interface and the redacted payload every exporter sends."""

from __future__ import annotations

from abc import ABC, abstractmethod

from niyamic_ai.guard import Decision


def decision_payload(d: Decision, conversation_id: str) -> dict:
    """The fields that leave the process. No turn text: only numbers, rule ids and
    redacted remedies, so nothing personal is exported even if redaction misses."""
    return {
        "conversation_id": conversation_id,
        "kind": d.kind,
        "turn_index": d.turn_index,
        "action": d.action,
        "signals": {k: round(v, 4) for k, v in d.signals.items()},
        "verdicts": {rid: {"verdict": s.verdict, "margin": s.margin}
                     for rid, s in d.states.items()},
        "fired": [f.to_dict() for f in d.fired],
        "latency_ms": {k: round(v, 3) for k, v in d.latency_ms.items()},
        "record_hash": d.record_hash,
    }


class Exporter(ABC):
    @abstractmethod
    def export(self, decision: Decision, conversation_id: str) -> None: ...

    def flush(self) -> None:  # pragma: no cover - default no-op
        pass
