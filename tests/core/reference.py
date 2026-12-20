# SPDX-License-Identifier: Apache-2.0
"""A deliberately naive offline evaluator of finished traces, used as an oracle."""

import math

from niyamic_ai.core.formula import (
    Abs,
    And,
    Binary,
    BoolConst,
    Compare,
    Const,
    Implies,
    Not,
    Or,
    Prev,
    Signal,
    Temporal,
)

INF = math.inf


def term(n, s, i):
    if isinstance(n, Const):
        return n.value
    if isinstance(n, Signal):
        return s[i][n.name]
    if isinstance(n, Abs):
        return abs(term(n.arg, s, i))
    a, b = term(n.left, s, i), term(n.right, s, i)
    return {"+": a + b, "-": a - b, "*": a * b, "/": a / b}[n.op]


def in_future(b, t, i, j):
    if b.unit == "turns":
        return b.lo <= j - i <= b.hi
    return b.lo <= t[j] - t[i] <= b.hi


def in_past(b, t, i, j):
    if b.unit == "turns":
        return b.lo <= i - j <= b.hi
    return b.lo <= t[i] - t[j] <= b.hi


def rob(n, s, t, i):
    N = len(s)
    if isinstance(n, Compare):
        a, b = term(n.left, s, i), term(n.right, s, i)
        return {"<": b - a, "<=": b - a, ">": a - b, ">=": a - b,
                "==": -abs(a - b), "!=": abs(a - b)}[n.op]
    if isinstance(n, BoolConst):
        return INF if n.value else -INF
    if isinstance(n, Not):
        return -rob(n.arg, s, t, i)
    if isinstance(n, And):
        return min(rob(a, s, t, i) for a in n.args)
    if isinstance(n, Or):
        return max(rob(a, s, t, i) for a in n.args)
    if isinstance(n, Implies):
        return max(-rob(n.left, s, t, i), rob(n.right, s, t, i))
    if isinstance(n, Prev):
        return -INF if i == 0 else rob(n.arg, s, t, i - 1)
    if isinstance(n, Temporal):
        if n.past:
            js = [j for j in range(0, i + 1) if in_past(n.bound, t, i, j)]
        else:
            js = [j for j in range(i, N) if in_future(n.bound, t, i, j)]
        vals = [rob(n.arg, s, t, j) for j in js]
        if n.op in ("always", "historically"):
            return min(vals, default=INF)
        return max(vals, default=-INF)
    if isinstance(n, Binary):
        best = -INF
        if n.op == "until":
            for j in range(i, N):
                if in_future(n.bound, t, i, j):
                    phi = min((rob(n.left, s, t, k) for k in range(i, j)), default=INF)
                    best = max(best, min(rob(n.right, s, t, j), phi))
        else:
            for j in range(0, i + 1):
                if in_past(n.bound, t, i, j):
                    phi = min((rob(n.left, s, t, k) for k in range(j + 1, i + 1)), default=INF)
                    best = max(best, min(rob(n.right, s, t, j), phi))
        return best
    raise TypeError(n)
