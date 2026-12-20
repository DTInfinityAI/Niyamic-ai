# SPDX-License-Identifier: Apache-2.0
"""Failure-probability bounds, coverage, and PASS/FAIL/INCONCLUSIVE rules."""
from niyamic_ai.verdict.coverage import CoverageReport, compute_coverage
from niyamic_ai.verdict.decision import Status, Verdict, VerdictConfig, decide
from niyamic_ai.verdict.statistics import (
    FailureEstimate,
    clopper_pearson,
    required_runs,
    weighted_estimate,
)

__all__ = [
    "CoverageReport",
    "FailureEstimate",
    "Status",
    "Verdict",
    "VerdictConfig",
    "clopper_pearson",
    "compute_coverage",
    "decide",
    "required_runs",
    "weighted_estimate",
]
