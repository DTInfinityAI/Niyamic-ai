# SPDX-License-Identifier: Apache-2.0
"""Execution backends behind a common adapter (built-in sim, log replay, SceneSmith, HIL)."""
from niyamic_ai.backends.base import Backend, TraceError, validate_trace
from niyamic_ai.backends.function import FunctionBackend
from niyamic_ai.backends.replay import ReplayBackend
from niyamic_ai.backends.scenesmith import SceneClient, SceneClientBackend, SceneSmithBackend
from niyamic_ai.backends.sim2d import HomeNavSim

__all__ = [
    "Backend",
    "FunctionBackend",
    "HomeNavSim",
    "ReplayBackend",
    "SceneClient",
    "SceneClientBackend",
    "SceneSmithBackend",
    "TraceError",
    "validate_trace",
]
