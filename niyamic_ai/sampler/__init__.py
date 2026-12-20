# SPDX-License-Identifier: Apache-2.0
"""Scenario generation: stratified coverage, log replay, importance sampling."""
from typing import Any

from niyamic_ai.odd.model import ODD
from niyamic_ai.sampler.base import Sampler, SamplingError, Scenario
from niyamic_ai.sampler.distributions import DistributionError, distribution_for
from niyamic_ai.sampler.fixed import FixedScenarioSampler
from niyamic_ai.sampler.importance import ImportanceSampler
from niyamic_ai.sampler.monte_carlo import MonteCarloSampler
from niyamic_ai.sampler.replay import LogReplaySampler
from niyamic_ai.sampler.stratified import StratifiedSampler

SAMPLERS: dict[str, type[Sampler]] = {
    "monte_carlo": MonteCarloSampler,
    "stratified": StratifiedSampler,
    "importance": ImportanceSampler,
    "replay": LogReplaySampler,
}


def make_sampler(kind: str, odd: ODD, **options: Any) -> Sampler:
    """Create a sampler by name: monte_carlo, stratified, importance or replay."""
    try:
        cls = SAMPLERS[kind]
    except KeyError:
        raise ValueError(f"unknown sampler {kind!r}; choose from {', '.join(SAMPLERS)}") from None
    return cls(odd, **options)


__all__ = [
    "SAMPLERS",
    "DistributionError",
    "FixedScenarioSampler",
    "ImportanceSampler",
    "LogReplaySampler",
    "MonteCarloSampler",
    "Sampler",
    "SamplingError",
    "Scenario",
    "StratifiedSampler",
    "distribution_for",
    "make_sampler",
]
