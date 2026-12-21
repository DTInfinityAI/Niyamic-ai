# SPDX-License-Identifier: Apache-2.0
"""Rules about sequences over time, which single-request policy engines cannot express.

OPA and Cedar judge one request at a time. Rules such as "no more than 2 restarts in 15
minutes" or "never scale down unless the error rate has been low for 10 minutes" need
history. The PDP keeps a stream of executed actions and metric samples, and checks
past-time STL formulas against it.

Each check asks: *if this action ran now, would a rule be broken?* The intent is added as
a hypothetical sample at the end of the stream (nothing is committed), and every rule
that applies is scored at that sample. Formulas must be past-time (``historically``,
``once``, ``since``, ``prev``), so the score is final, not pending.

Signals a formula can read:

* ``act_<action>``: 1 on the sample of that action, else 0 (non-identifier characters in
  the action name become ``_``);
* each declared metric, held at its last observed value;
* derived signals: ``count`` (matching executed actions in a window, this one included)
  and ``change`` (a metric's value now minus its value ``window_s`` ago).

Streams are split by ``scope`` (an intent field, usually ``resource``). Metric samples
tagged with that field apply to that scope only; untagged samples apply to every scope.
"""
from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from niyamic_ai.core.formula import Binary, FormulaError, Node, Temporal, parse, signals_of
from niyamic_ai.core.monitor import OnlineMonitor
from niyamic_ai.pdp.model import (
    FIELDS,
    Attribute,
    Condition,
    Intent,
    Match,
    PolicyError,
)

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def action_signal(action: str) -> str:
    return "act_" + re.sub(r"[^A-Za-z0-9_]", "_", action)


def _future_ops(node: Node) -> list[str]:
    out, stack = [], [node]
    while stack:
        n = stack.pop()
        if isinstance(n, (Temporal, Binary)) and not n.past:
            out.append(n.op)
        stack.extend(n.children())
    return out


@dataclass(frozen=True)
class Derived:
    name: str
    kind: str  # "count" or "change"
    window_s: float
    count: Condition = Condition()
    metric: str = ""


@dataclass(frozen=True)
class TemporalRule:
    id: str
    formula: str
    node: Node
    effect: str  # "forbid" or "approve"
    applies_to: Condition
    reason: str = ""
    lookback_s: float = 0.0


@dataclass
class TemporalSpec:
    scope: str = "resource"
    horizon_s: float = 3600.0
    on_missing: str = "deny"
    metrics: tuple[str, ...] = ()
    derived: dict[str, Derived] = field(default_factory=dict)
    rules: tuple[TemporalRule, ...] = ()

    @classmethod
    def parse(cls, raw: Mapping[str, Any] | None,
              schema: Mapping[str, Attribute]) -> TemporalSpec | None:
        if not raw:
            return None
        known = {"scope", "horizon_s", "on_missing", "metrics", "derived", "rules"}
        extra = set(raw) - known
        if extra:
            raise PolicyError(f"temporal: unknown keys {', '.join(sorted(extra))}")
        scope = raw.get("scope", "resource")
        if scope != "global" and scope not in FIELDS:
            raise PolicyError(f"temporal.scope must be 'global' or one of {', '.join(FIELDS)}")
        horizon = float(raw.get("horizon_s", 3600))
        on_missing = raw.get("on_missing", "deny")
        if on_missing not in ("deny", "allow"):
            raise PolicyError("temporal.on_missing must be 'deny' or 'allow'")
        metrics = tuple(raw.get("metrics") or ())
        for m in metrics:
            if not isinstance(m, str) or not _NAME.match(m) or m.startswith("act_"):
                raise PolicyError(f"temporal.metrics: {m!r} is not a valid signal name")
        derived: dict[str, Derived] = {}
        for name, d in (raw.get("derived") or {}).items():
            where = f"temporal.derived.{name}"
            if not _NAME.match(name) or name.startswith("act_") or name in metrics:
                raise PolicyError(f"{where}: invalid or duplicate signal name")
            if not isinstance(d, Mapping) or "window_s" not in d:
                raise PolicyError(f"{where}: needs window_s and one of count or change")
            window = float(d["window_s"])
            if not 0 < window <= horizon:
                raise PolicyError(f"{where}.window_s must be in (0, horizon_s]")
            if ("count" in d) == ("change" in d):
                raise PolicyError(f"{where}: give exactly one of count or change")
            if "count" in d:
                derived[name] = Derived(name, "count", window,
                                        count=Condition.parse(d["count"], f"{where}.count",
                                                              schema))
            else:
                if d["change"] not in metrics:
                    raise PolicyError(f"{where}.change must name a declared metric")
                derived[name] = Derived(name, "change", window, metric=d["change"])
        rules = []
        seen: set[str] = set()
        for i, r in enumerate(raw.get("rules") or ()):
            where = f"temporal.rules[{i}]"
            rid = r.get("id")
            if not rid or rid in seen:
                raise PolicyError(f"{where}: needs a unique id")
            seen.add(rid)
            effect = r.get("effect", "forbid")
            if effect not in ("forbid", "approve"):
                raise PolicyError(f"{where}.effect must be forbid or approve")
            try:
                node = parse(str(r.get("formula", "")))
            except FormulaError as e:
                raise PolicyError(f"{where}.formula: {e}") from None
            future = _future_ops(node)
            if future:
                raise PolicyError(f"{where}.formula uses {', '.join(sorted(set(future)))}: "
                                  "a PDP can only look back, so use historically, once, "
                                  "since or prev")
            for s in signals_of(node):
                if not (s in metrics or s in derived or s.startswith("act_")):
                    raise PolicyError(f"{where}.formula reads unknown signal {s!r}")
            lookback = _lookback(node, where)
            if lookback > horizon:
                raise PolicyError(f"{where}.formula looks back {lookback:g}s, "
                                  "beyond horizon_s")
            rules.append(TemporalRule(rid, str(r["formula"]), node, effect,
                                      Condition.parse(r.get("applies_to"),
                                                      f"{where}.applies_to", schema),
                                      str(r.get("reason", "")), lookback))
        return cls(scope, horizon, on_missing, metrics, derived, tuple(rules))


def _lookback(node: Node, where: str) -> float:
    """How far back a formula reads, in seconds. Every window needs bounds in seconds:
    history is trimmed to ``horizon_s``, so an unbounded ``once(...)`` would silently
    mean "within whatever history is kept"."""
    best, stack = 0.0, [node]
    while stack:
        n = stack.pop()
        if isinstance(n, (Temporal, Binary)):
            b = n.bound
            if b.unit != "seconds" or b.hi == float("inf"):
                raise PolicyError(f"{where}.formula: give {n.op} a window in seconds, "
                                  f"for example {n.op}[0s:600s](...)")
            best = max(best, float(b.hi))
        stack.extend(n.children())
    return best


# ----- the stream -----------------------------------------------------------------

@dataclass(frozen=True)
class Sample:
    t: float
    intent: Intent | None = None  # an executed action, or None for a metric sample
    metrics: Mapping[str, float] = field(default_factory=dict)
    tags: Mapping[str, str] = field(default_factory=dict)


class EventStream:
    """Executed actions and metric samples, shared by every policy that reads them."""

    def __init__(self, horizon_s: float = 3600.0) -> None:
        self.horizon_s = horizon_s
        self._samples: list[Sample] = []
        self._lock = threading.Lock()

    def record(self, intent: Intent, t: float) -> None:
        self._append(Sample(t, intent=intent))

    def observe(self, metrics: Mapping[str, float], t: float,
                tags: Mapping[str, str] | None = None) -> None:
        clean = {}
        for k, v in metrics.items():
            if not _NAME.match(str(k)) or isinstance(v, bool) or not isinstance(v, (int, float)):
                raise PolicyError(f"metric {k!r} must be a name with a numeric value")
            clean[str(k)] = float(v)
        bad = set(tags or {}) - set(FIELDS)
        if bad:
            raise PolicyError(f"metric tags must be intent fields, not {', '.join(sorted(bad))}")
        self._append(Sample(t, metrics=clean, tags=dict(tags or {})))

    def samples(self) -> list[Sample]:
        with self._lock:
            return list(self._samples)

    def _append(self, s: Sample) -> None:
        with self._lock:
            if self._samples and s.t < self._samples[-1].t:
                raise PolicyError(f"time went backwards: {s.t} after {self._samples[-1].t}")
            self._samples.append(s)
            cutoff = s.t - self.horizon_s
            # Keep one sample older than the horizon: it holds the metric values then.
            drop = 0
            while drop + 1 < len(self._samples) and self._samples[drop + 1].t < cutoff:
                drop += 1
            if drop:
                del self._samples[:drop]


@dataclass
class TemporalResult:
    matches: list[Match]
    checked: list[dict[str, Any]]

    @property
    def ok(self) -> bool:
        return not self.matches


def evaluate(spec: TemporalSpec, stream: EventStream, intent: Intent, t: float
             ) -> TemporalResult:
    """Score every applicable rule at a hypothetical sample for ``intent`` at time ``t``."""
    rules = [r for r in spec.rules if r.applies_to.matches(intent)]
    if not rules:
        return TemporalResult([], [])
    scope_value = None if spec.scope == "global" else intent.get(spec.scope)
    history = [s for s in stream.samples() if _in_scope(s, spec.scope, scope_value)]
    if history and t < history[-1].t:
        t = history[-1].t
    samples = history + [Sample(t, intent=intent)]
    rows, missing = _signal_rows(spec, samples)
    mon = OnlineMonitor({r.id: r.node for r in rules})
    for (st, values) in rows:
        mon.push(values, st)
    last = mon.n - 1
    matches, checked = [], []
    for r in rules:
        # A gap anywhere in the window the rule reads counts, so a missing value is never
        # mistaken for a healthy one.
        start = t - r.lookback_s
        seen = set().union(*(missing[i] for i, (st, _) in enumerate(rows) if st >= start))
        gaps = sorted(s for s in signals_of(r.node) if s in seen)
        if gaps:
            if spec.on_missing == "deny":
                why = f"no data for {', '.join(gaps)} (on_missing: deny)"
                matches.append(Match(r.id, r.effect, why, temporal=True))
                checked.append({"rule": r.id, "ok": False, "margin": None, "missing": gaps})
            else:
                checked.append({"rule": r.id, "ok": True, "margin": None, "missing": gaps})
            continue
        lo, hi = mon.interval(r.node, last)
        margin = lo if lo == hi else None
        ok = hi >= 0
        checked.append({"rule": r.id, "ok": ok, "margin": margin})
        if not ok:
            matches.append(Match(r.id, r.effect, r.reason or r.formula, temporal=True,
                                 margin=hi))
    return TemporalResult(matches, checked)


def _in_scope(s: Sample, scope: str, value: Any) -> bool:
    if scope == "global":
        return True
    if s.intent is not None:
        return s.intent.get(scope) == value
    tag = s.tags.get(scope)
    return tag is None or tag == value


def _signal_rows(spec: TemporalSpec, samples: list[Sample]
                 ) -> tuple[list[tuple[float, dict[str, float]]], list[set[str]]]:
    actions = set()
    for r in spec.rules:
        actions |= {s for s in signals_of(r.node) if s.startswith("act_")}
    held: dict[str, float] = {}
    held_series: list[dict[str, float]] = []
    for s in samples:
        held.update({k: v for k, v in s.metrics.items() if k in spec.metrics})
        held_series.append(dict(held))
    times = [s.t for s in samples]
    rows: list[tuple[float, dict[str, float]]] = []
    missing: list[set[str]] = []
    for i, s in enumerate(samples):
        gaps: set[str] = set()
        values: dict[str, float] = {}
        act = action_signal(s.intent.action) if s.intent is not None else None
        for a in actions:
            values[a] = 1.0 if a == act else 0.0
        for m in spec.metrics:
            if m in held_series[i]:
                values[m] = held_series[i][m]
            else:
                values[m] = 0.0
                gaps.add(m)
        for d in spec.derived.values():
            lo_t = s.t - d.window_s
            if d.kind == "count":
                cond = d.count
                assert cond is not None
                n = 0
                for j in range(i + 1):
                    done = samples[j].intent
                    if done is not None and samples[j].t > lo_t and cond.matches(done):
                        n += 1
                values[d.name] = float(n)
            else:
                now = held_series[i].get(d.metric)
                base = None
                for j in range(i, -1, -1):
                    if times[j] <= lo_t:
                        base = held_series[j].get(d.metric)
                        break
                if now is None or base is None:
                    values[d.name] = 0.0
                    gaps.add(d.name)
                else:
                    values[d.name] = now - base
        rows.append((s.t, values))
        missing.append(gaps)
    return rows, missing
