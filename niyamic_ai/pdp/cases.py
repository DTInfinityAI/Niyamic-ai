# SPDX-License-Identifier: Apache-2.0
"""Unit-test a policy against replayed incidents.

A cases file lists incidents. Each one is a sequence of steps on a fresh PDP: metric
samples, executed actions and decisions with the expected answer::

    defaults:
      intent: {principal: agent:executor, resource: deploy/checkout, env: prod}
    cases:
      - name: restart storm
        steps:
          - {t: 0,  executed: {action: restart_pod}}
          - {t: 60, executed: {action: restart_pod}}
          - {t: 90, decide: {action: restart_pod}, expect: deny}

Intents in steps are merged over ``defaults.intent`` (``context`` is merged too).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from niyamic_ai.pdp.engine import Policy, PolicyDecisionPoint
from niyamic_ai.pdp.model import DECISIONS, PolicyError


@dataclass
class StepResult:
    case: str
    step: int
    expected: str
    got: str
    reason: str

    @property
    def ok(self) -> bool:
        return self.expected == self.got


@dataclass
class CaseReport:
    results: list[StepResult] = field(default_factory=list)

    @property
    def failures(self) -> list[StepResult]:
        return [r for r in self.results if not r.ok]

    @property
    def ok(self) -> bool:
        return bool(self.results) and not self.failures


def load_cases(path: str | Path) -> dict[str, Any]:
    raw = yaml.safe_load(Path(path).read_text("utf-8")) or {}
    if not isinstance(raw, Mapping) or not raw.get("cases"):
        raise PolicyError(f"{path}: expected a 'cases' list")
    return dict(raw)


def run_cases(policy: Policy, cases: Mapping[str, Any]) -> CaseReport:
    base = dict((cases.get("defaults") or {}).get("intent") or {})
    report = CaseReport()
    for case in cases["cases"]:
        name = str(case.get("name", "case"))
        pdp = PolicyDecisionPoint(policy, clock=lambda: 0.0)
        for i, step in enumerate(case.get("steps") or ()):
            t = float(step.get("t", 0))
            if "metrics" in step:
                pdp.observe(step["metrics"], t, step.get("tags"))
            elif "executed" in step:
                pdp.executed(_merge(base, step["executed"]), t)
            elif "decide" in step:
                expected = step.get("expect")
                if expected not in DECISIONS:
                    raise PolicyError(f"{name} step {i}: expect must be one of "
                                      f"{', '.join(DECISIONS)}")
                d = pdp.decide(_merge(base, step["decide"]), t)
                report.results.append(StepResult(name, i, expected, d.decision, d.reason))
            else:
                raise PolicyError(f"{name} step {i}: use metrics, executed or decide")
    return report


def _merge(base: Mapping[str, Any], intent: Mapping[str, Any]) -> dict[str, Any]:
    out = {**base, **intent}
    out["context"] = {**(base.get("context") or {}), **(intent.get("context") or {})}
    return out
