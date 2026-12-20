# SPDX-License-Identifier: Apache-2.0
"""Strict input models for the MCP tools: unknown fields are rejected everywhere."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Backends a tool call may name, and the options it may set for each. Anything that is a
# path or a command (server binaries, checkouts) comes from the server's own configuration,
# never from tool arguments.
BACKEND_OPTIONS: dict[str, set[str]] = {
    "sim2d": {"dt", "horizon"},
    "matlab_mcp": {"env_hash", "batch_size", "timeout_s"},
}


class BackendInput(Strict):
    type: Literal["sim2d", "matlab_mcp"]
    options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("options")
    @classmethod
    def _allowed(cls, v: dict[str, Any], info: Any) -> dict[str, Any]:
        kind = info.data.get("type")
        allowed = BACKEND_OPTIONS.get(kind, set())
        unknown = sorted(set(v) - allowed)
        if unknown:
            raise ValueError(f"options {unknown} are not allowed for backend {kind!r} "
                             f"(allowed: {sorted(allowed)})")
        for key, value in v.items():
            if not isinstance(value, (int, float, str, bool)) or isinstance(value, str) and \
                    len(value) > 64:
                raise ValueError(f"option {key!r} must be a short scalar")
        return v


class SamplerInput(Strict):
    type: Literal["monte_carlo", "stratified", "importance"] = "stratified"
    options: dict[str, float] = Field(default_factory=dict)


class VerdictInput(Strict):
    max_failure_prob: float = Field(0.05, gt=0, lt=1)
    confidence: float = Field(0.95, gt=0.5, lt=1)
    min_coverage: float = Field(0.0, ge=0, le=1)
    min_runs: int = Field(1, ge=1)
    fail_on: list[Literal["critical", "major", "minor"]] = Field(
        default_factory=lambda: ["critical", "major"])


class RunConfigInput(Strict):
    backend: BackendInput
    sampler: SamplerInput = Field(default_factory=SamplerInput)
    runs: int = Field(200, ge=1)
    batch_size: int | None = Field(None, ge=1)
    seed: int = Field(0, ge=0)
    verdict: VerdictInput = Field(default_factory=VerdictInput)


class EnvOptionsInput(Strict):
    """Options for ``niyamic_ai_build_environment``: data only, never code or paths."""

    model: Literal["auto", "ecm_thevenin", "simscape_battery"] = "auto"
    cell: dict[str, float | list[float]] = Field(
        default_factory=dict, description="cell constants: q_nom_ah, r0_ref_ohm, r1_ohm, c1_f, "
        "c_th_j_per_k, r_th_k_per_w, eta, ea_over_r_k, t_ref_c, cooling_factor_reduced, "
        "cooling_factor_failed, and the OCV table ocv_soc and ocv_v (lists)")
    dt_s: float = Field(10.0, gt=0, le=600)
    horizon_s: float = Field(7200.0, gt=0, le=86400)
