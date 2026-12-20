# SPDX-License-Identifier: Apache-2.0
"""Run Niyamic-ai inside agent frameworks.

* :mod:`niyamic_ai.adapters.langgraph` - a LangGraph node (stateless; series kept in state)
* :mod:`niyamic_ai.adapters.claude_agent_sdk` - Claude Agent SDK hooks
* :mod:`niyamic_ai.adapters.pipecat` - a Pipecat frame processor for voice pipelines

Each module imports its framework lazily, so ``import niyamic_ai`` never needs them.
"""
