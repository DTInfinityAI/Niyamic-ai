# SPDX-License-Identifier: Apache-2.0
"""Niyamic-ai: temporal guardrails for AI agents.

Write rules about behaviour over time ("never ask for an OTP", "no offer within three
turns of a refusal", "verify identity before sharing account data") as signal temporal
logic, and Niyamic-ai checks every turn online, blocks or rewrites violating replies, and
keeps a tamper-evident record of each decision.

The physical-AI scenario-testing toolkit (ODD, sampling, STL verdicts) lives in the same
package; see docs/physical-ai.md.
"""
__version__ = "0.8.2"

from niyamic_ai.guard import Decision, Guard  # noqa: E402
from niyamic_ai.harness import EvaluationResult, RunRecord, evaluate  # noqa: E402
from niyamic_ai.metrics import STLSpec, load_specs  # noqa: E402
from niyamic_ai.odd import ODD, load_odd, validate_odd  # noqa: E402
from niyamic_ai.quick import MockProvider, rule  # noqa: E402
from niyamic_ai.verdict import Status, VerdictConfig  # noqa: E402

__all__ = [
    "Decision",
    "Guard",
    "MockProvider",
    "rule",
    "ODD",
    "EvaluationResult",
    "RunRecord",
    "STLSpec",
    "Status",
    "VerdictConfig",
    "__version__",
    "evaluate",
    "load_odd",
    "load_specs",
    "validate_odd",
]
