# SPDX-License-Identifier: Apache-2.0
"""Niyam as an MCP server: ODD authoring, ontology resolution, environment builds and
evaluations as tools for agents (Claude Code, GitHub Copilot, Microsoft Foundry).

Install with ``pip install "niyam[mcp]"`` and run ``niyam-mcp`` (or ``niyam mcp serve``).
The verdict path is unchanged: tools queue evaluations that run the same harness as
``niyam run``, and every result is derived from the evidence report.
"""
