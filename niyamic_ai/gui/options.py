# SPDX-License-Identifier: Apache-2.0
"""Command-line options of the GUI server, importable without the ``[gui]`` extra."""
from __future__ import annotations

from typing import Any


def add_arguments(p: Any) -> None:
    p.add_argument("--root", default=".", help="workspace: holds policies.yaml and .niyamic-ai/")
    p.add_argument("--policies", help="policy allowlist (default ROOT/policies.yaml)")
    p.add_argument("--host", default="127.0.0.1",
                   help="bind address (default 127.0.0.1; others need NIYAMIC_AI_GUI_TOKEN)")
    p.add_argument("--port", type=int, default=8770)
    p.add_argument("--allowed-host", action="append", default=[],
                   help="extra Host header to accept, e.g. behind a reverse proxy (repeatable)")
    p.add_argument("--max-concurrent", type=int, default=1, help="evaluation jobs at once")
