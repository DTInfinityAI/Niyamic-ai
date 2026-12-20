# SPDX-License-Identifier: Apache-2.0
"""Run Niyam inside agent frameworks.

* :mod:`niyam.adapters.langgraph` - a LangGraph node (stateless; series kept in state)
* :mod:`niyam.adapters.claude_agent_sdk` - Claude Agent SDK hooks
* :mod:`niyam.adapters.pipecat` - a Pipecat frame processor for voice pipelines

Each module imports its framework lazily, so ``import niyam`` never needs them.
"""
