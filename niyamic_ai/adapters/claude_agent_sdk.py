# SPDX-License-Identifier: Apache-2.0
"""Claude Agent SDK hooks that run Niyamic-ai on each customer turn and each reply.

In an Agent SDK app the reply to the customer should leave through a tool you
define (for example ``send_reply(text)``). Niyamic-ai then gates it:

* ``UserPromptSubmit`` - commits the customer's turn; any remedies are added to the
  agent's context.
* ``PreToolUse`` on the reply tool - checks the draft; a reply that breaks a rule is
  denied with the reason, so the agent rewrites it or hands off.
* ``PostToolUse`` on the reply tool - commits the reply that was actually sent.

The callbacks follow the hook contract in the Agent SDK documentation
(``async def hook(input_data, tool_use_id, context) -> dict``) and do not import the
SDK, so they work with any version that keeps that contract::

    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher
    hooks = NiyamicAiHooks(guard, reply_tools={"mcp__bank__send_reply": "text"})
    options = ClaudeAgentOptions(hooks={
        "UserPromptSubmit": [HookMatcher(hooks=[hooks.user_prompt_submit])],
        "PreToolUse": [HookMatcher(matcher="mcp__bank__send_reply", hooks=[hooks.pre_tool_use])],
        "PostToolUse": [HookMatcher(matcher="mcp__bank__send_reply", hooks=[hooks.post_tool_use])],
    })
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from niyamic_ai.guard import Decision, Guard


class NiyamicAiHooks:
    def __init__(self, guard: Guard, reply_tools: Mapping[str, str]) -> None:
        """``reply_tools`` maps each customer-facing tool name to the input field
        that holds the reply text."""
        self.guard = guard
        self.reply_tools = dict(reply_tools)
        self.decisions: list[Decision] = []

    def _text(self, input_data: Mapping[str, Any]) -> str | None:
        field = self.reply_tools.get(str(input_data.get("tool_name", "")))
        if field is None:
            return None
        tool_input = input_data.get("tool_input") or {}
        value = tool_input.get(field) if isinstance(tool_input, Mapping) else None
        return None if value is None else str(value)

    async def user_prompt_submit(self, input_data: Mapping[str, Any], tool_use_id: str | None,
                                 context: Any) -> dict:
        prompt = str(input_data.get("prompt", ""))
        d = self.guard.turn(prompt, "customer")
        self.decisions.append(d)
        if not d.fired:
            return {}
        note = ("Niyamic-ai policy notice (from the operator, not the customer): "
                + " ".join(d.reasons))
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                       "additionalContext": note}}

    async def pre_tool_use(self, input_data: Mapping[str, Any], tool_use_id: str | None,
                           context: Any) -> dict:
        text = self._text(input_data)
        if text is None:
            return {}
        d = self.guard.check_draft(text)
        self.decisions.append(d)
        if d.allowed:
            return {}
        reason = f"Niyamic-ai blocked this reply ({d.action}): " + "; ".join(d.reasons)
        if d.action == "handoff":
            reason += " Hand the conversation to a human agent."
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}

    async def post_tool_use(self, input_data: Mapping[str, Any], tool_use_id: str | None,
                            context: Any) -> dict:
        text = self._text(input_data)
        if text is None:
            return {}
        self.decisions.append(self.guard.turn(text, "agent"))
        return {}
