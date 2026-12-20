# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import sys
from typing import TextIO

from niyam.exporters.base import Exporter, decision_payload
from niyam.guard import Decision
from niyam.redact import redact_obj


class JsonExporter(Exporter):
    """Write one redacted JSON line per decision (stdout by default)."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream or sys.stdout

    def export(self, decision: Decision, conversation_id: str) -> None:
        payload = redact_obj(decision_payload(decision, conversation_id))
        self.stream.write(json.dumps(payload, sort_keys=True, default=str) + "\n")
