# SPDX-License-Identifier: Apache-2.0
"""Online (streaming) STL monitoring with robustness intervals.

Each call to :meth:`OnlineMonitor.push` adds one turn (a dict of signal values and a
timestamp). For every formula the monitor returns the robustness of the formula at
the first turn as an interval ``[lo, hi]`` that bounds the final robustness over every
possible continuation of the conversation:

* ``hi < 0`` - the formula is already violated, whatever happens next;
* ``lo >= 0`` - the formula is already satisfied, whatever happens next;
* otherwise - pending.

Robustness is the usual quantitative STL semantics: ``x <= c`` has margin ``c - x``,
``and`` is ``min``, ``or`` is ``max``, ``always`` is ``min`` over its window,
``eventually`` is ``max``. Unknown future turns count as ``(-inf, +inf)``. After
:meth:`finish` the trace is complete, windows are cut at the last turn, ``always``
over an empty window is ``+inf`` and ``eventually`` over an empty window is ``-inf``.

Two built-in signals are always available: ``turn`` (0, 1, 2, ...) and
``elapsed_s`` (seconds since the first turn).

Values that can no longer change are cached, so a turn costs roughly the size of
the formula for past-time formulas and for ``always``/``eventually`` at the top level.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass

from niyamic_ai.core.formula import (
    Abs,
    And,
    Arith,
    Binary,
    BoolConst,
    Compare,
    Const,
    Implies,
    Node,
    Not,
    Or,
    Prev,
    Signal,
    Temporal,
    parse,
    signals_of,
)

__all__ = [
    "BUILTIN_SIGNALS", "Interval", "MonitorError", "RuleState", "OnlineMonitor", "verdict_of",
]

INF = math.inf
Interval = tuple[float, float]
UNKNOWN: Interval = (-INF, INF)
TRUE: Interval = (INF, INF)
FALSE: Interval = (-INF, -INF)
BUILTIN_SIGNALS = frozenset({"turn", "elapsed_s"})


class MonitorError(ValueError):
    """Bad input to the monitor (a missing signal, a timestamp going backwards...)."""


def verdict_of(iv: Interval) -> str:
    """``"violated"``, ``"satisfied"`` or ``"pending"`` for a robustness interval."""
    lo, hi = iv
    if hi < 0:
        return "violated"
    if lo >= 0:
        return "satisfied"
    return "pending"


@dataclass(frozen=True)
class RuleState:
    """The state of one formula after a turn."""

    name: str
    lo: float
    hi: float
    verdict: str
    turn: int
    violated_at: int | None = None  # first turn at which the verdict became "violated"

    @property
    def margin(self) -> float | None:
        """A single robustness number: the best case so far if it is finite, else the
        worst case. ``None`` when nothing is known yet."""
        if math.isfinite(self.hi):
            return self.hi
        if math.isfinite(self.lo):
            return self.lo
        return None

    @property
    def final(self) -> bool:
        return self.verdict != "pending"

    def to_dict(self) -> dict:
        def num(v: float) -> float | str:
            return v if math.isfinite(v) else ("inf" if v > 0 else "-inf")

        return {
            "rule": self.name,
            "verdict": self.verdict,
            "lo": num(self.lo),
            "hi": num(self.hi),
            "margin": self.margin,
            "turn": self.turn,
            "violated_at": self.violated_at,
        }


def _cmp(op: str, a: float, b: float) -> float:
    if op in ("<", "<="):
        d = b - a
    elif op in (">", ">="):
        d = a - b
    elif op == "==":
        d = -abs(a - b)
    else:  # !=
        d = abs(a - b)
    return 0.0 if math.isnan(d) else d


class OnlineMonitor:
    """Evaluate a set of named formulas over a growing trace of turns.

    >>> m = OnlineMonitor({"no_otp": "always(asks_otp < 0.5)"})
    >>> m.push({"asks_otp": 0.0})["no_otp"].verdict
    'pending'
    >>> m.push({"asks_otp": 1.0})["no_otp"].verdict
    'violated'
    """

    def __init__(self, formulas: Mapping[str, Node | str]) -> None:
        if not formulas:
            raise MonitorError("give the monitor at least one formula")
        self.formulas: dict[str, Node] = {
            name: parse(f) if isinstance(f, str) else f for name, f in formulas.items()
        }
        self.signals: set[str] = set()
        for node in self.formulas.values():
            self.signals |= signals_of(node)
        self.samples: list[dict[str, float]] = []
        self.times: list[float] = []
        self.finished = False
        self._violated_at: dict[str, int] = {}
        self._cache: dict[tuple[int, int], Interval] = {}
        self._partial: dict[tuple[int, int], tuple[int, float, float]] = {}
        self._prefix: dict[tuple[int, str], list[Interval]] = {}
        self._scratch: dict | None = None  # set while peeking
        # Caches are keyed by id(node), so every tree evaluated here is kept alive: a tree
        # freed after an interval() call could give its id to a different formula.
        self._adhoc: dict[str, Node] = {}
        self._pinned: dict[int, Node] = {}

    # ----- public API -------------------------------------------------------------

    @property
    def n(self) -> int:
        return len(self.samples)

    def push(self, signals: Mapping[str, float], t: float | None = None) -> dict[str, RuleState]:
        """Add a turn and return the state of every formula."""
        self._append(signals, t)
        states = self._states()
        for name, st in states.items():
            if st.verdict == "violated" and name not in self._violated_at:
                self._violated_at[name] = st.turn
        return {name: self._with_violation(st) for name, st in states.items()}

    def peek(self, signals: Mapping[str, float], t: float | None = None) -> dict[str, RuleState]:
        """What the states would be if this turn were added; the monitor is unchanged.

        Use it to check a draft reply before it is sent."""
        self._append(signals, t)
        self._scratch = {"cache": {}, "partial": {}, "prefix": {}}
        try:
            states = self._states()
        finally:
            self._scratch = None
            self.samples.pop()
            self.times.pop()
        out = {}
        for name, st in states.items():
            first = self._violated_at.get(name)
            if st.verdict == "violated" and first is None:
                first = st.turn
            out[name] = RuleState(st.name, st.lo, st.hi, st.verdict, st.turn, first)
        return out

    def finish(self) -> dict[str, RuleState]:
        """Mark the trace complete; every verdict becomes final."""
        self.finished = True
        # Values cached as final stay valid; partial aggregates do too (they only
        # cover known turns). Nothing to clear.
        states = self._states()
        for name, st in states.items():
            if st.verdict == "violated" and name not in self._violated_at:
                self._violated_at[name] = st.turn
        return {name: self._with_violation(st) for name, st in states.items()}

    def state(self) -> dict[str, RuleState]:
        """The current state of every formula without adding a turn."""
        return {name: self._with_violation(st) for name, st in self._states().items()}

    def interval(self, formula: str | Node, i: int = 0) -> Interval:
        """Robustness interval of any formula at turn ``i`` on the current trace."""
        if isinstance(formula, str):
            node = self._adhoc.get(formula)
            if node is None:
                node = self._adhoc[formula] = parse(formula)
        else:
            node = self._pinned.setdefault(id(formula), formula)
        return self._eval(node, i)

    # ----- internals --------------------------------------------------------------

    def _append(self, signals: Mapping[str, float], t: float | None) -> None:
        if self.finished:
            raise MonitorError("the trace is finished; start a new monitor")
        n = self.n
        if t is None:
            t = float(n) if n == 0 else self.times[-1] + 1.0
        t = float(t)
        if not math.isfinite(t):
            raise MonitorError(f"turn {n}: timestamp must be finite")
        if self.times and t < self.times[-1]:
            raise MonitorError(f"turn {n}: timestamp {t} is earlier than {self.times[-1]}")
        sample: dict[str, float] = {}
        for k, v in signals.items():
            if k in BUILTIN_SIGNALS:
                raise MonitorError(f"{k!r} is a built-in signal and cannot be set")
            try:
                fv = float(v)
            except (TypeError, ValueError) as e:
                raise MonitorError(f"turn {n}: signal {k!r} is not a number: {v!r}") from e
            if math.isnan(fv):
                raise MonitorError(f"turn {n}: signal {k!r} is NaN")
            sample[k] = fv
        missing = (self.signals - BUILTIN_SIGNALS) - sample.keys()
        if missing:
            raise MonitorError(f"turn {n}: missing signals {sorted(missing)}")
        sample["turn"] = float(n)
        sample["elapsed_s"] = t - (self.times[0] if self.times else t)
        self.samples.append(sample)
        self.times.append(t)

    def _states(self) -> dict[str, RuleState]:
        turn = self.n - 1
        out = {}
        for name, node in self.formulas.items():
            lo, hi = self._eval(node, 0) if self.n else UNKNOWN
            out[name] = RuleState(name, lo, hi, verdict_of((lo, hi)), turn)
        return out

    def _with_violation(self, st: RuleState) -> RuleState:
        return RuleState(st.name, st.lo, st.hi, st.verdict, st.turn, self._violated_at.get(st.name))

    # cache helpers (writes go to the scratch overlay while peeking)

    def _get(self, kind: str, key):
        if self._scratch is not None:
            v = self._scratch[kind].get(key)
            if v is not None:
                return v
        return getattr(self, "_" + kind).get(key)

    def _put(self, kind: str, key, value) -> None:
        target = self._scratch[kind] if self._scratch is not None else getattr(self, "_" + kind)
        target[key] = value

    # evaluation

    def _eval(self, node: Node, i: int) -> Interval:
        n = self.n
        if i >= n:
            if self.finished:  # windows are cut at the end, so this is only reached
                return FALSE  # by prev-free paths past the end; treat as false
            return UNKNOWN
        key = (id(node), i)
        hit = self._get("cache", key)
        if hit is not None:
            return hit
        iv = self._compute(node, i)
        if iv[0] == iv[1]:
            self._put("cache", key, iv)
        return iv

    def _term(self, node: Node, i: int) -> float:
        if isinstance(node, Const):
            return node.value
        if isinstance(node, Signal):
            try:
                return self.samples[i][node.name]
            except KeyError:
                raise MonitorError(f"turn {i}: missing signal {node.name!r}") from None
        if isinstance(node, Abs):
            return abs(self._term(node.arg, i))
        if isinstance(node, Arith):
            a, b = self._term(node.left, i), self._term(node.right, i)
            if node.op == "+":
                return a + b
            if node.op == "-":
                return a - b
            if node.op == "*":
                return a * b
            if b == 0:
                raise MonitorError(f"turn {i}: division by zero in {node}")
            return a / b
        raise MonitorError(f"{node} is not an arithmetic term")

    def _compute(self, node: Node, i: int) -> Interval:
        if isinstance(node, Compare):
            r = _cmp(node.op, self._term(node.left, i), self._term(node.right, i))
            return (r, r)
        if isinstance(node, BoolConst):
            return TRUE if node.value else FALSE
        if isinstance(node, Not):
            lo, hi = self._eval(node.arg, i)
            return (-hi, -lo)
        if isinstance(node, And):
            ivs = [self._eval(a, i) for a in node.args]
            return (min(v[0] for v in ivs), min(v[1] for v in ivs))
        if isinstance(node, Or):
            ivs = [self._eval(a, i) for a in node.args]
            return (max(v[0] for v in ivs), max(v[1] for v in ivs))
        if isinstance(node, Implies):
            llo, lhi = self._eval(node.left, i)
            rlo, rhi = self._eval(node.right, i)
            return (max(-lhi, rlo), max(-llo, rhi))
        if isinstance(node, Prev):
            return FALSE if i == 0 else self._eval(node.arg, i - 1)
        if isinstance(node, Temporal):
            return self._past(node, i) if node.past else self._future(node, i)
        if isinstance(node, Binary):
            return self._since(node, i) if node.past else self._until(node, i)
        raise MonitorError(f"cannot evaluate {node!r}")

    # windows

    def _future_window(self, b, i: int) -> tuple[int, int, bool]:
        """Known turn range [start, stop) of a future window at turn i, and whether
        unknown turns may still fall into it."""
        n = self.n
        if b.unit == "turns":
            start = i + int(b.lo)
            stop = n if b.hi == INF else min(n, i + int(b.hi) + 1)
            unknown = (not self.finished) and (b.hi == INF or i + b.hi >= n)
        else:
            t0 = self.times[i]
            start = bisect_left(self.times, t0 + b.lo, lo=i)
            stop = n if b.hi == INF else bisect_right(self.times, t0 + b.hi, lo=i)
            unknown = (not self.finished) and (b.hi == INF or self.times[-1] <= t0 + b.hi)
        return start, max(start, stop), unknown

    def _past_window(self, b, i: int) -> tuple[int, int]:
        """Turn range [start, stop) of a past window at turn i."""
        if b.unit == "turns":
            stop = i - int(b.lo) + 1
            start = 0 if b.hi == INF else i - int(b.hi)
        else:
            t0 = self.times[i]
            stop = bisect_right(self.times, t0 - b.lo, hi=i + 1)
            start = 0 if b.hi == INF else bisect_left(self.times, t0 - b.hi, hi=i + 1)
        return max(0, start), max(0, stop)

    def _future(self, node: Temporal, i: int) -> Interval:
        is_min = node.op == "always"
        start, stop, unknown = self._future_window(node.bound, i)
        empty = TRUE if is_min else FALSE
        acc_lo, acc_hi = empty
        j = start
        pkey = (id(node), i)
        if node.bound.hi == INF:
            part = self._get("partial", pkey)
            if part is not None:
                j, acc_lo, acc_hi = part
        agg = min if is_min else max
        contiguous = True
        for k in range(j, stop):
            lo, hi = self._eval(node.arg, k)
            acc_lo, acc_hi = agg(acc_lo, lo), agg(acc_hi, hi)
            if node.bound.hi == INF and contiguous:
                if lo == hi:
                    self._put("partial", pkey, (k + 1, acc_lo, acc_hi))
                else:
                    contiguous = False
        if unknown:
            if is_min:
                acc_lo = -INF
            else:
                acc_hi = INF
        return (acc_lo, acc_hi)

    def _prefix_agg(self, node: Node, op: str, m: int) -> Interval:
        """Aggregate of node over turns [0, m] (min for historically, max for once)."""
        is_min = op == "historically"
        agg = min if is_min else max
        if m < 0:
            return TRUE if is_min else FALSE
        key = (id(node), op)
        pref = self._get("prefix", key)
        if pref is None:
            pref = []
        if m < len(pref):
            return pref[m]
        if self._scratch is not None and key not in self._scratch["prefix"]:
            pref = list(pref)  # copy-on-write while peeking
        acc = pref[-1] if pref else (TRUE if is_min else FALSE)
        extend = True
        for k in range(len(pref), m + 1):
            lo, hi = self._eval(node, k)
            acc = (agg(acc[0], lo), agg(acc[1], hi))
            if extend and acc[0] == acc[1] and lo == hi:
                pref.append(acc)
            else:
                extend = False
        self._put("prefix", key, pref)
        return acc

    def _past(self, node: Temporal, i: int) -> Interval:
        is_min = node.op == "historically"
        start, stop = self._past_window(node.bound, i)
        if start == 0 and stop > 0:
            return self._prefix_agg(node.arg, node.op, stop - 1)
        agg = min if is_min else max
        acc_lo, acc_hi = TRUE if is_min else FALSE
        for k in range(start, stop):
            lo, hi = self._eval(node.arg, k)
            acc_lo, acc_hi = agg(acc_lo, lo), agg(acc_hi, hi)
        return (acc_lo, acc_hi)

    def _until(self, node: Binary, i: int) -> Interval:
        # max over j in window of min(psi(j), min over k in [i, j) of phi(k))
        start, stop, unknown = self._future_window(node.bound, i)
        best_lo, best_hi = FALSE
        run_lo, run_hi = TRUE
        last = stop if stop > start else start
        for k in range(i, max(last, start)):
            if k >= start:
                plo, phi_ = self._eval(node.right, k)
                best_lo = max(best_lo, min(plo, run_lo))
                best_hi = max(best_hi, min(phi_, run_hi))
            lo, hi = self._eval(node.left, k)
            run_lo, run_hi = min(run_lo, lo), min(run_hi, hi)
        if unknown:
            # Unknown later turns: psi there is unknown and phi up to them is at most
            # the running minimum over every known turn from i.
            for k in range(max(last, i), self.n):
                lo, hi = self._eval(node.left, k)
                run_lo, run_hi = min(run_lo, lo), min(run_hi, hi)
            best_hi = max(best_hi, run_hi)
        return (best_lo, best_hi)

    def _since(self, node: Binary, i: int) -> Interval:
        # max over j in past window of min(psi(j), min over k in (j, i] of phi(k))
        start, stop = self._past_window(node.bound, i)
        best_lo, best_hi = FALSE
        run_lo, run_hi = TRUE
        for j in range(i, start - 1, -1):
            if j < stop:
                plo, phi_ = self._eval(node.right, j)
                best_lo = max(best_lo, min(plo, run_lo))
                best_hi = max(best_hi, min(phi_, run_hi))
            lo, hi = self._eval(node.left, j)
            run_lo, run_hi = min(run_lo, lo), min(run_hi, hi)
            # Earlier j contribute min(psi(j), run) <= run, so once the running
            # minimum is no better than the best so far, the result cannot change.
            if j <= stop and run_lo <= best_lo and run_hi <= best_hi:
                break
        return (best_lo, best_hi)
