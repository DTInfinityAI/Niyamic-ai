# SPDX-License-Identifier: Apache-2.0
import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from reference import rob

from niyamic_ai.core import MonitorError, OnlineMonitor, RuleState, parse, verdict_of

INF = math.inf


def run(formula, xs, ts=None, finish=True, key="x"):
    m = OnlineMonitor({"f": formula})
    out = []
    for i, x in enumerate(xs):
        sample = x if isinstance(x, dict) else {key: x}
        out.append(m.push(sample, None if ts is None else ts[i])["f"])
    if finish:
        out.append(m.finish()["f"])
    return out


# ----- atoms and booleans -------------------------------------------------------------


@pytest.mark.parametrize(
    "formula,x,expected",
    [
        ("x <= 1", 0.25, 0.75),
        ("x < 1", 2, -1),
        ("x >= 1", 3, 2),
        ("x > 1", 0, -1),
        ("x == 1", 3, -2),
        ("x != 1", 3, 2),
        ("abs(x) - 1 < 0", -3, -2),
        ("x * 2 / 4 + 1 - 1 <= 1", 2, 0),
    ],
)
def test_atom_robustness(formula, x, expected):
    assert run(formula, [x], finish=False)[0].hi == pytest.approx(expected)


def test_booleans_and_constants():
    s = run("x > 0 and not (x > 5) or false", [3], finish=False)[0]
    assert s.lo == s.hi == 2
    assert run("true", [0], finish=False)[0].verdict == "satisfied"
    assert run("false", [0], finish=False)[0].verdict == "violated"
    assert run("x > 0 implies x > 2", [1], finish=False)[0].hi == pytest.approx(-1)


# ----- future operators ---------------------------------------------------------------


def test_always_pending_then_violated_then_final():
    out = run("always(x < 1)", [0, 0.5, 2, 0])
    assert [s.verdict for s in out] == ["pending", "pending", "violated", "violated", "violated"]
    assert out[1].hi == pytest.approx(0.5) and out[1].lo == -INF
    assert out[2].violated_at == 2 and out[-1].violated_at == 2


def test_always_satisfied_only_at_finish():
    out = run("always(x < 1)", [0, 0])
    assert out[1].verdict == "pending" and out[2].verdict == "satisfied"
    assert out[2].lo == out[2].hi == 1


def test_eventually_turn_bounds():
    out = run("eventually[0:1](x > 0.5)", [0, 1])
    assert out[0].verdict == "pending" and out[1].verdict == "satisfied"
    out = run("eventually[0:1](x > 0.5)", [0, 0, 5])
    assert out[1].verdict == "violated" and out[1].violated_at == 1


def test_eventually_unbounded_satisfies_early():
    out = run("eventually(x > 0.5)", [0, 1, 0], finish=False)
    assert [s.verdict for s in out] == ["pending", "satisfied", "satisfied"]


def test_bounded_always_with_offset():
    # no x>0 in turns 1..2 after turn 0
    assert run("always[1:2](x < 0.5)", [1, 0, 0])[-1].verdict == "satisfied"
    assert run("always[1:2](x < 0.5)", [0, 0, 1])[2].verdict == "violated"
    assert run("always[1:2](x < 0.5)", [0, 0, 0, 1])[-1].verdict == "satisfied"


def test_seconds_bounds_future():
    f = "eventually[0s:10s](x > 0.5)"
    assert run(f, [0, 0, 1], ts=[0, 4, 9])[-1].verdict == "satisfied"
    out = run(f, [0, 0, 1], ts=[0, 4, 11])
    assert out[2].verdict == "violated"
    # a turn at exactly t0 + 10 is still unknown -> pending until a later turn arrives
    out = run(f, [0, 0], ts=[0, 10], finish=False)
    assert out[1].verdict == "pending"


def test_until():
    f = "until[0:3](x < 1, y > 0.5)"
    mk = lambda xs, ys: [{"x": a, "y": b} for a, b in zip(xs, ys, strict=False)]  # noqa: E731
    assert run(f, mk([0, 0, 0], [0, 0, 1]))[-1].verdict == "satisfied"
    assert run(f, mk([0, 2, 0], [0, 0, 1]))[-1].verdict == "violated"
    out = run(f, mk([0, 0], [0, 0]), finish=False)
    assert out[-1].verdict == "pending"
    assert run(f, mk([0, 0, 0, 0, 0], [0, 0, 0, 0, 1]))[-1].verdict == "violated"


def test_until_unknown_tail_upper_bound():
    m = OnlineMonitor({"f": "until(x < 1, y > 0.5)"})
    s = m.push({"x": 3, "y": 0})["f"]
    assert s.verdict == "violated"  # phi broken at turn 0 before psi ever held


# ----- past operators ----------------------------------------------------------------


def test_once_and_historically():
    out = run("always(a > 0.5 implies once(b > 0.5))",
              [{"a": 0, "b": 1}, {"a": 1, "b": 0}])
    assert out[-1].verdict == "satisfied"
    out = run("always(a > 0.5 implies once(b > 0.5))",
              [{"a": 0, "b": 0}, {"a": 1, "b": 0}, {"a": 0, "b": 1}])
    assert out[1].verdict == "violated"
    out = run("always(historically[0:1](x > 0.5))", [1, 1, 0])
    assert out[2].verdict == "violated"


def test_past_windows_turns_and_seconds():
    m = OnlineMonitor({"f": "x > 0.5"})
    for x in (1, 0, 0):
        m.push({"x": x})
    assert m.interval("once[2:3](x > 0.5)", 2) == (0.5, 0.5)
    assert m.interval("once[1:1](x > 0.5)", 0) == (-INF, -INF)  # empty window
    assert m.interval("historically[1:2](x > 0.5)", 0) == (INF, INF)
    assert m.interval("historically[1:2](x > 0.5)", 2) == (-0.5, -0.5)
    assert run("always(historically[0s:5s](x > 0.5) implies y > 0.5)",
               [{"x": 1, "y": 0}, {"x": 1, "y": 1}], ts=[0, 6])[1].verdict == "violated"
    assert run("always(once[2s:inf](x > 0.5) implies y > 0.5)",
               [{"x": 1, "y": 1}, {"x": 0, "y": 0}], ts=[0, 1])[-1].verdict == "satisfied"


def test_since_and_prev():
    f = "always(since(x > 0.5, y > 0.5) or z > 0.5)"
    seq = [{"x": 0, "y": 0, "z": 1}, {"x": 1, "y": 1, "z": 0}, {"x": 1, "y": 0, "z": 0}]
    assert run(f, seq)[-1].verdict == "satisfied"
    seq.append({"x": 0, "y": 0, "z": 0})
    assert run(f, seq)[-1].verdict == "violated"
    out = run("always(prev(x > 0.5) implies y > 0.5)",
              [{"x": 1, "y": 0}, {"x": 0, "y": 1}, {"x": 0, "y": 0}])
    assert out[-1].verdict == "satisfied"
    assert run("prev(x > 0.5)", [5], finish=False)[0].verdict == "violated"


def test_builtin_signals():
    out = run("always(elapsed_s < 30 or done > 0.5)", [{"done": 0}, {"done": 0}], ts=[100, 131])
    assert out[1].verdict == "violated"
    assert run("always(turn < 1.5)", [0, 0, 0])[2].violated_at == 2


# ----- BFSI frustration rule (seconds window + elapsed) ------------------------------


def test_sustained_frustration_rule():
    f = "always(not (historically[0s:60s](frustration > 0.8) and elapsed_s >= 60))"
    out = run(f, [0.9, 0.9, 0.9], ts=[0, 30, 59], key="frustration")
    assert out[-1].verdict == "satisfied"
    out = run(f, [0.9, 0.9, 0.9], ts=[0, 30, 61], key="frustration")
    assert out[2].verdict == "violated"
    out = run(f, [0.9, 0.2, 0.9], ts=[0, 30, 61], key="frustration")
    assert out[-1].verdict == "satisfied"


# ----- API behaviour -----------------------------------------------------------------


def test_peek_does_not_change_state():
    m = OnlineMonitor({"f": "always(x < 1)", "g": "always[1:2](x < 1)"})
    m.push({"x": 0})
    p = m.peek({"x": 5})
    assert p["f"].verdict == "violated" and p["f"].violated_at == 1
    assert m.n == 1 and m.state()["f"].verdict == "pending"
    assert m.push({"x": 0})["f"].verdict == "pending"
    assert m.peek({"x": 0})["g"].verdict == "satisfied"  # window [1,2] now known
    assert m.state()["g"].verdict == "pending"


def test_peek_after_violation_keeps_first_turn():
    m = OnlineMonitor({"f": "always(x < 1)"})
    m.push({"x": 5})
    assert m.peek({"x": 0})["f"].violated_at == 0


def test_errors():
    with pytest.raises(MonitorError):
        OnlineMonitor({})
    m = OnlineMonitor({"f": "always(x < 1)"})
    with pytest.raises(MonitorError, match="missing"):
        m.push({"y": 1})
    with pytest.raises(MonitorError, match="built-in"):
        m.push({"x": 0, "turn": 3})
    with pytest.raises(MonitorError, match="not a number"):
        m.push({"x": "abc"})
    with pytest.raises(MonitorError, match="NaN"):
        m.push({"x": float("nan")})
    m.push({"x": 0}, 5)
    with pytest.raises(MonitorError, match="earlier"):
        m.push({"x": 0}, 4)
    with pytest.raises(MonitorError, match="finite"):
        m.push({"x": 0}, INF)
    m.finish()
    with pytest.raises(MonitorError, match="finished"):
        m.push({"x": 0})
    m2 = OnlineMonitor({"f": "always(x / y < 1)"})
    with pytest.raises(MonitorError, match="division"):
        m2.push({"x": 1, "y": 0})


def test_state_before_any_turn_and_interval_api():
    m = OnlineMonitor({"f": "always(x < 1)"})
    assert m.state()["f"].verdict == "pending" and m.state()["f"].margin is None
    m.push({"x": 0.5})
    assert m.interval("x < 1") == (0.5, 0.5)
    assert m.interval(parse("eventually(x > 2)")) == (-0.5 * 3, INF)


def test_rule_state_helpers():
    s = RuleState("r", -INF, 0.5, "pending", 3)
    assert s.margin == 0.5 and not s.final
    assert s.to_dict()["lo"] == "-inf"
    assert RuleState("r", 0.25, INF, "satisfied", 0).margin == 0.25
    assert RuleState("r", 1, INF, "satisfied", 0).to_dict()["hi"] == "inf"
    assert verdict_of((-1, -0.1)) == "violated"
    assert verdict_of((0, 1)) == "satisfied"


def test_bool_signal_values_and_default_timestamps():
    m = OnlineMonitor({"f": "always(elapsed_s <= 1)"})
    m.push({})
    assert m.push({})["f"].verdict == "pending"
    assert m.push({})["f"].verdict == "violated"  # default 1 s per turn


def test_long_trace_is_incremental():
    import time

    m = OnlineMonitor({"r": "always(a > 0.5 implies once(b > 0.5))",
                       "s": "always(c > 0.5 implies always[1:3](d < 0.5))"})
    t0 = time.perf_counter()
    for i in range(2000):
        m.push({"a": i % 7 == 0, "b": i > 3, "c": 0, "d": 0})
    assert time.perf_counter() - t0 < 5


# ----- property tests ------------------------------------------------------------------

SIGNALS = ["x", "y"]


def atoms():
    return st.builds(
        lambda s, op, c: f"{s} {op} {c}",
        st.sampled_from(SIGNALS),
        st.sampled_from(["<", "<=", ">", ">="]),
        st.sampled_from([0, 0.5, 1]),
    )


def bounds():
    turns = st.tuples(st.integers(0, 2), st.integers(0, 3)).map(
        lambda ab: f"[{min(ab)}:{max(ab)}]")
    secs = st.tuples(st.integers(0, 3), st.integers(0, 6)).map(
        lambda ab: f"[{min(ab)}s:{max(ab)}s]")
    return st.one_of(st.just(""), turns, secs, st.just("[1:inf]"))


def formulas():
    def extend(children):
        un = st.builds(lambda op, b, c: f"{op}{b}({c})",
                       st.sampled_from(["always", "eventually", "historically", "once"]),
                       bounds(), children)
        bi = st.builds(lambda op, b, lhs, rhs: f"{op}{b}({lhs}, {rhs})",
                       st.sampled_from(["until", "since"]), bounds(), children, children)
        bo = st.builds(lambda op, lhs, rhs: f"({lhs}) {op} ({rhs})",
                       st.sampled_from(["and", "or", "implies"]), children, children)
        neg = children.map(lambda c: f"not ({c})")
        prev = children.map(lambda c: f"prev({c})")
        return st.one_of(un, bi, bo, neg, prev)

    return st.recursive(atoms(), extend, max_leaves=5)


traces = st.lists(
    st.tuples(st.sampled_from([0.0, 0.25, 0.5, 1.0]), st.sampled_from([0.0, 0.5, 1.0]),
              st.sampled_from([0.0, 1.0, 2.5])),
    min_size=1, max_size=7)


def _times(tr):
    t, out = 0.0, []
    for _, _, dt in tr:
        t += dt
        out.append(t)
    return out


SET = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@SET
@given(formulas(), traces)
def test_finished_robustness_matches_reference(f, tr):
    node = parse(f)
    samples = [{"x": x, "y": y} for x, y, _ in tr]
    ts = _times(tr)
    m = OnlineMonitor({"f": node})
    for s, t in zip(samples, ts, strict=False):
        m.push(s, t)
    fin = m.finish()["f"]
    ref = rob(node, [dict(s, turn=i, elapsed_s=t - ts[0]) for i, (s, t) in
                     enumerate(zip(samples, ts, strict=False))], ts, 0)
    assert fin.lo == fin.hi
    assert fin.lo == pytest.approx(ref)


@SET
@given(formulas(), traces, st.data())
def test_prefix_intervals_are_sound_and_nested(f, tr, data):
    """Every prefix interval contains the final robustness of every continuation, and
    intervals only shrink as turns arrive."""
    node = parse(f)
    samples = [{"x": x, "y": y} for x, y, _ in tr]
    ts = _times(tr)
    m = OnlineMonitor({"f": node})
    ivs = []
    for s, t in zip(samples, ts, strict=False):
        st_ = m.push(s, t)["f"]
        ivs.append((st_.lo, st_.hi))
    final = m.finish()["f"].lo
    for lo, hi in ivs:
        assert lo <= final + 1e-9 and final <= hi + 1e-9
    for (lo1, hi1), (lo2, hi2) in zip(ivs, ivs[1:], strict=False):
        assert lo1 <= lo2 + 1e-9 and hi2 <= hi1 + 1e-9


@SET
@given(formulas(), traces)
def test_peek_equals_push(f, tr):
    node = parse(f)
    ts = _times(tr)
    a, b = OnlineMonitor({"f": node}), OnlineMonitor({"f": node})
    for (x, y, _), t in zip(tr, ts, strict=False):
        s = {"x": x, "y": y}
        peeked = a.peek(s, t)["f"]
        pushed = b.push(s, t)["f"]
        a.push(s, t)
        assert (peeked.lo, peeked.hi) == (pushed.lo, pushed.hi)


@SET
@given(formulas(), traces)
def test_negation_duality(f, tr):
    ts = _times(tr)
    m = OnlineMonitor({"f": f, "nf": f"not ({f})"})
    for (x, y, _), t in zip(tr, ts, strict=False):
        s = m.push({"x": x, "y": y}, t)
        assert s["nf"].lo == -s["f"].hi and s["nf"].hi == -s["f"].lo


def test_unbounded_since_does_not_rescan_history():
    """Per-turn work for since[...:inf] stays bounded as the conversation grows."""
    def evals_for_last_turns(n):
        m = OnlineMonitor({"r": "always(not since[60s:inf](f > 0.8, f > 0.8))"})
        calls = 0
        orig = m._eval

        def counting(node, i):
            nonlocal calls
            calls += 1
            return orig(node, i)

        m._eval = counting
        for i in range(n):
            if i == n - 50:
                calls = 0
            m.push({"f": 0.9 if i % 16 in (13, 14) else 0.1}, float(i * 6))
        return calls

    assert evals_for_last_turns(2000) <= 2 * evals_for_last_turns(200)


def test_interval_with_fresh_formulas_never_reuses_another_formulas_cache():
    # interval() parses each string; a parsed tree dropped after the call can free its id for
    # a different formula, which must not inherit the old formula's cached value.
    m = OnlineMonitor({"f": "x > 0.5"})
    for x in (1, 0, 0, 1, 0):
        m.push({"x": x})
    formulas = ["once[1:2](x > 0.5)", "historically[1:2](x > 0.5)", "x > 0.5",
                "once[0:4](x > 0.5)", "historically[0:1](x > 0.5)", "not (x > 0.5)"]
    for _ in range(200):
        for f in formulas:
            for i in range(5):
                fresh = OnlineMonitor({"f": "x > 0.5"})
                for x in (1, 0, 0, 1, 0):
                    fresh.push({"x": x})
                assert m.interval(f, i) == fresh.interval(f, i), (f, i)
