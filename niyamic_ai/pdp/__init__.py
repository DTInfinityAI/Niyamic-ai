# SPDX-License-Identifier: Apache-2.0
"""A policy decision point (PDP) for agent actions.

The executor sends a structured intent (who, on whose behalf, which action, on which
resource, in which environment, plus typed facts) and gets ``allow``,
``needs_approval`` or ``deny`` with a reason. The PDP never sees a prompt: the intent
schema only accepts identifiers, numbers and booleans. A prompt-injected agent can ask
for anything, but only the policy decides.

Static rules use Cedar-like semantics (``forbid`` beats ``approve`` beats ``permit``,
default deny). Temporal rules, written in past-time STL over the stream of executed
actions and metrics, cover what single-request engines cannot: "no more than 2 restarts
in 15 minutes", "no scale-down unless the error rate has been low for 10 minutes". Their
outcome is also passed to other engines as ``context.temporal_ok``.
"""
from niyamic_ai.pdp.engine import OpaPolicy, PDPDecision, Policy, PolicyBackend, PolicyDecisionPoint
from niyamic_ai.pdp.model import DECISIONS, Intent, PolicyError
from niyamic_ai.pdp.temporal import EventStream, TemporalSpec

__all__ = [
    "DECISIONS",
    "EventStream",
    "Intent",
    "OpaPolicy",
    "PDPDecision",
    "Policy",
    "PolicyBackend",
    "PolicyDecisionPoint",
    "PolicyError",
    "TemporalSpec",
]
