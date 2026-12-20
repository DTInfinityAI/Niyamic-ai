# SPDX-License-Identifier: Apache-2.0
"""Niyamic-ai as pytest (or unittest) assertions.

Conversations (temporal guardrails for agents):

    from niyamic_ai.testing import assert_holds, assert_violates

    def test_agent_backs_off_after_refusal():
        assert_violates(guard, CONVERSATION, "no_upsell_after_no", at_turn=2)

A conversation is a list of ``(speaker, text)`` pairs, dicts with ``speaker``,
``text`` and optionally ``t``, or :class:`~niyamic_ai.signals.base.Turn` objects. Each call
resets the guard first, so one guard can serve many tests.

Robot policies (scenario verdicts):

    from niyamic_ai.testing import assert_verdict

    def test_charge_controller():
        assert_verdict("examples/battery_bms/run_tuned.yaml", "PASS")

The run goes through the same path as ``niyamic-ai run``
(:func:`niyamic_ai.runner.execute`) and writes
the same evidence report. On a mismatch the assertion message gives the verdict's reasons,
the per-spec numbers and the report path.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from niyamic_ai.runner import RunOutcome

if TYPE_CHECKING:
    from niyamic_ai.guard import Decision, Guard


class VerdictMismatch(AssertionError):
    def __init__(self, message: str, outcome: RunOutcome):
        super().__init__(message)
        self.outcome = outcome


def run_config(config: str | Path, *, runs: int | None = None, seed: int | None = None,
               output: str | Path | None = None, junit: str | Path | None = None,
               **overrides: Any) -> RunOutcome:
    """Run an evaluation from a run config and return its outcome."""
    from niyamic_ai.config import load_run_config
    from niyamic_ai.runner import execute

    cfg = load_run_config(config, runs=runs, seed=seed)
    for key, value in overrides.items():
        if not hasattr(cfg.verdict, key):
            raise TypeError(f"unknown verdict override {key!r}")
        setattr(cfg.verdict, key, value)
    outcome = execute(cfg, output=Path(output) if output else None)
    if junit:
        from niyamic_ai.ledger.junit import write_junit

        write_junit(outcome.report, str(junit))
    return outcome


def assert_verdict(config: str | Path, expected: str = "PASS", **kwargs: Any) -> RunOutcome:
    """Run ``config`` and assert its verdict is ``expected`` (PASS, FAIL or INCONCLUSIVE).

    Keyword arguments go to :func:`run_config` (``runs``, ``seed``, ``output``, ``junit``,
    and verdict overrides such as ``max_failure_prob``).
    """
    expected = expected.upper()
    if expected not in ("PASS", "FAIL", "INCONCLUSIVE"):
        raise ValueError("expected must be PASS, FAIL or INCONCLUSIVE")
    outcome = run_config(config, **kwargs)
    status = outcome.result.status
    status = getattr(status, "value", status)
    if str(status) != expected:
        results = outcome.report["results"]
        lines = [f"expected verdict {expected}, got {status} for {config}"]
        lines += [f"  - {r}" for r in results["verdict"]["reasons"]]
        for name, est in results["per_spec"].items():
            lines.append(f"  {name}: {est['failures']}/{est['n']} violated "
                         f"(upper {est['upper']:.4g})")
        lines.append(f"  report: {outcome.report_path}")
        raise VerdictMismatch("\n".join(lines), outcome)
    return outcome


__all__ = ["VerdictMismatch", "assert_verdict", "run_config"]


# ----- conversations ------------------------------------------------------------


@dataclass
class Run:
    decisions: list[Decision]
    violations: dict[str, int] = field(default_factory=dict)  # rule id -> first turn

    def explain(self) -> str:
        if not self.violations:
            return "no rule was violated"
        return "; ".join(f"{r} at turn {t}" for r, t in sorted(self.violations.items(),
                                                               key=lambda x: x[1]))


def _turns(conversation: Iterable[Any]) -> list:
    from niyamic_ai.signals.base import Turn

    out: list[Turn] = []
    for i, item in enumerate(conversation):
        if isinstance(item, Turn):
            out.append(item)
        elif isinstance(item, Mapping):
            out.append(Turn(item["speaker"], item["text"], float(item.get("t", i)),
                            item.get("meta", {})))
        else:
            speaker, text = item
            out.append(Turn(speaker, text, float(i)))
    return out


def run(guard: Guard, conversation: Sequence[Any]) -> Run:
    """Reset ``guard``, feed every turn, finish, and report first violations."""
    guard.reset()
    from niyamic_ai.signals.base import Turn  # noqa: F401  (used by _turns)

    decisions = [guard.turn(t, speaker=t.speaker, t=t.t) for t in _turns(conversation)]
    violations: dict[str, int] = {}
    for rid, st in guard.finish().items():
        if st.violated_at is not None:
            violations[rid] = st.violated_at
    return Run(decisions, violations)


def assert_holds(guard: Guard, conversation: Sequence[Any],
                 rules: Iterable[str] | None = None) -> Run:
    r = run(guard, conversation)
    bad = {k: v for k, v in r.violations.items() if rules is None or k in set(rules)}
    if bad:
        raise AssertionError("expected no violations, got: " + Run(r.decisions, bad).explain())
    return r


def assert_violates(guard: Guard, conversation: Sequence[Any], rule_id: str,
                    at_turn: int | None = None) -> Run:
    r = run(guard, conversation)
    if rule_id not in r.violations:
        raise AssertionError(f"expected {rule_id} to be violated; {r.explain()}")
    if at_turn is not None and r.violations[rule_id] != at_turn:
        raise AssertionError(
            f"expected {rule_id} to be violated at turn {at_turn}, "
            f"got turn {r.violations[rule_id]}")
    return r
