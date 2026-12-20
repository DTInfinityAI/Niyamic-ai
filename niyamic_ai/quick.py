# SPDX-License-Identifier: Apache-2.0
"""The shortest path to a working guard: rules as strings, signals from a function.

    >>> from niyamic_ai import Guard, rule
    >>> guard = Guard.quick(
    ...     [rule("no_upsell_after_no", "always(no > 0.5 -> not eventually[1:3](offer > 0.5))")],
    ...     signals=lambda turn: {"no": "no thanks" in turn.text.lower(),
    ...                           "offer": "upgrade" in turn.text.lower()})
    >>> [guard.turn(text, speaker=who).action for who, text in [
    ...     ("agent", "Want to upgrade?"), ("customer", "No thanks."),
    ...     ("agent", "Are you sure? Upgrade today!")]]
    ['allow', 'allow', 'block']

``MockProvider`` needs no network and no keys. Swap it for ``KeywordProvider``,
``OpenJevProvider`` or ``ClaudeProvider`` when you move past the prototype.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from niyamic_ai.rules.model import Rule, RulePack
from niyamic_ai.signals.base import Catalogue, ModelInfo, Question, SignalProvider, Turn

SignalFn = Callable[[Turn], Mapping[str, Any]]

_ACTION = {"block", "rewrite", "alert", "handoff"}


def rule(id: str, formula: str, action: str = "block", description: str = "",
         severity: str = "high", **thresholds: float) -> Rule:
    """Build a rule in one line. Signal names are read from the formula."""
    from niyamic_ai.core.formula import parse, signals_of
    from niyamic_ai.core.monitor import BUILTIN_SIGNALS

    if action not in _ACTION:
        raise ValueError(f"action must be one of {sorted(_ACTION)}")
    filled = formula
    for k, v in thresholds.items():
        filled = filled.replace("{" + k + "}", str(v))
    sigs = sorted(signals_of(parse(filled)) - BUILTIN_SIGNALS)
    return Rule.from_dict({
        "id": id, "description": description or id.replace("_", " "),
        "signals": sigs, "formula": formula, "thresholds": dict(thresholds),
        "severity": severity, "action": action,
    })


class MockProvider(SignalProvider):
    """Signals from a plain Python function ``fn(turn) -> {signal: value}``.

    Booleans become 1.0 or 0.0. Missing signals are 0. Use it for quickstarts, unit
    tests of rules, and replaying labelled data."""

    def __init__(self, fn: SignalFn, signals: Iterable[str], name: str = "mock") -> None:
        qs = {s: Question(signal=s, text=s) for s in sorted(set(signals))}
        super().__init__(Catalogue(name, "1", qs))
        self._fn = fn

    @property
    def model(self) -> ModelInfo:
        return ModelInfo("mock", "1", "Apache-2.0")

    def _answer(self, turn: Turn, history: Sequence[Turn],
                questions: list[Question]) -> dict[str, float]:
        got = self._fn(turn) or {}
        return {q.signal: float(got.get(q.signal, 0.0)) for q in questions}


def quick_guard(rules: Sequence[Rule], signals: SignalFn, **kw: Any):
    from niyamic_ai.guard import Guard

    pack = RulePack.from_rules(rules, "quick")
    return Guard(pack, MockProvider(signals, pack.signals), **kw)
