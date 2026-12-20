# SPDX-License-Identifier: Apache-2.0
"""Command-line options of the MCP server, importable without the ``[mcp]`` extra."""
from __future__ import annotations

import argparse


def make_parser(prog: str = "niyamic-ai-mcp") -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=prog, description="Run the Niyamic-ai MCP server.")
    add_arguments(p)
    return p


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    p.add_argument("--host", default="127.0.0.1",
                   help="HTTP bind address (default 127.0.0.1; others need --auth)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--auth", choices=["none", "token", "entra"], default=None,
                   help="HTTP auth: a static bearer token (NIYAMIC_AI_MCP_TOKEN) or Entra ID JWTs "
                        "(default: token for http)")
    p.add_argument("--public-url", help="the URL clients use, for auth metadata "
                                        "(default http://HOST:PORT/mcp)")
    p.add_argument("--allowed-host", action="append", default=[],
                   help="Host header to accept behind a proxy (repeatable)")
    p.add_argument("--entra-tenant", help="Entra tenant id (--auth entra)")
    p.add_argument("--entra-audience", help="the server app's Application ID URI or client id")
    p.add_argument("--entra-role", action="append", default=[],
                   help="app role a caller must hold (repeatable), e.g. Niyamic-ai.Run")
    p.add_argument("--entra-scope", action="append", default=[],
                   help="delegated scope a caller may hold instead (repeatable)")
    p.add_argument("--root", default=".", help="workspace: holds policies.yaml and .niyamic-ai/")
    p.add_argument("--policies", help="policy allowlist (default ROOT/policies.yaml)")
    p.add_argument("--max-concurrent", type=int, default=1,
                   help="evaluation jobs run at once (default 1: one MATLAB licence)")
    p.add_argument("--log-level", default="INFO")
