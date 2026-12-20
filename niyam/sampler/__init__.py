# SPDX-License-Identifier: Apache-2.0
"""Scenario generation: stratified coverage, log replay, importance sampling."""
from typing import Any

from niyam.odd.model import ODD
from niyam.sampler.base import Sampler, SamplingError, Scenario
from niyam.sampler.distributions import DistributionError, distribution_for
from niyam.sampler.fixed import FixedScenarioSampler
from niyam.sampler.importance import ImportanceSampler
from niyam.sampler.monte_carlo import MonteCarloSampler
from niyam.sampler.replay import LogReplaySampler
from niyam.sampler.stratified import StratifiedSampler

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
