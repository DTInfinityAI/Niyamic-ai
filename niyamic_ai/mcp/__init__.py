# SPDX-License-Identifier: Apache-2.0
"""Niyamic-ai as an MCP server: ODD authoring, ontology resolution, environment builds and
evaluations as tools for agents (Claude Code, GitHub Copilot, Microsoft Foundry).

Install with ``pip install "niyamic-ai[mcp]"`` and run ``niyamic-ai-mcp``
(or ``niyamic-ai mcp serve``).
The verdict path is unchanged: tools queue evaluations that run the same harness as
``niyamic-ai run``, and every result is derived from the evidence report.
"""
