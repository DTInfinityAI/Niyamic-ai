# SPDX-License-Identifier: Apache-2.0
"""Niyamic-ai core: STL formulas and online monitoring with robustness intervals.

The offline, sampled-trace monitor built on RTAMT that the physical-AI harness uses
lives in :mod:`niyamic_ai.monitor`; this package is the streaming monitor for
conversations, with bounds in turns or seconds and past-time operators.
"""

from niyamic_ai.core.formula import Bound, FormulaError, Node, parse, signals_of
from niyamic_ai.core.monitor import (
    BUILTIN_SIGNALS,
    MonitorError,
    OnlineMonitor,
    RuleState,
    verdict_of,
)

__all__ = [
    "BUILTIN_SIGNALS",
    "Bound",
    "FormulaError",
    "MonitorError",
    "Node",
    "OnlineMonitor",
    "RuleState",
    "parse",
    "signals_of",
    "verdict_of",
]
