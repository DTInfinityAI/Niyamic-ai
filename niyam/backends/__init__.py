# SPDX-License-Identifier: Apache-2.0
"""Execution backends behind a common adapter (built-in sim, log replay, SceneSmith, HIL)."""
from niyam.backends.base import Backend, TraceError, validate_trace
from niyam.backends.function import FunctionBackend
from niyam.backends.replay import ReplayBackend
from niyam.backends.scenesmith import SceneClient, SceneClientBackend, SceneSmithBackend
from niyam.backends.sim2d import HomeNavSim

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
