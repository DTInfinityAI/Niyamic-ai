# SPDX-License-Identifier: Apache-2.0
import math

import pytest

from niyamic_ai.core.formula import (
    Abs,
    And,
    Arith,
    Binary,
    BoolConst,
    Bound,
    Compare,
    Const,
    FormulaError,
    Implies,
    Not,
    Or,
    Prev,
    Signal,
    Temporal,
    parse,
    signals_of,
)


def test_comparison_and_arith():
    n = parse("abs(x - 2) * 3 <= y / 2 + 1")
    assert isinstance(n, Compare) and n.op == "<="
    assert isinstance(n.left, Arith) and isinstance(n.left.left, Abs)
    assert signals_of(n) == {"x", "y"}


def test_boolean_precedence():
    n = parse("a > 0 or b > 0 and c > 0 implies d > 0")
    assert isinstance(n, Implies)
    assert isinstance(n.left, Or) and isinstance(n.left.args[1], And)


def test_implies_is_right_associative_and_arrow():
    n = parse("a > 0 -> b > 0 -> c > 0")
    assert isinstance(n, Implies) and isinstance(n.right, Implies)


def test_symbol_operators_and_not():
    n = parse("!(a > 0) && b > 0 || c > 0")
    assert isinstance(n, Or) and isinstance(n.args[0], And)
    assert isinstance(n.args[0].args[0], Not)


@pytest.mark.parametrize(
    "text,op,bound",
    [
        ("always(x < 1)", "always", Bound()),
        ("G(x < 1)", "always", Bound()),
        ("eventually[0:1](x > 0)", "eventually", Bound(0, 1)),
        ("F[2:5](x > 0)", "eventually", Bound(2, 5)),
        ("historically[0s:60s](x > 0.8)", "historically", Bound(0, 60, "seconds")),
        ("H[0:60s](x > 0.8)", "historically", Bound(0, 60, "seconds")),
        ("once[1:inf](x > 0)", "once", Bound(1, math.inf)),
        ("O(x > 0)", "once", Bound()),
        ("P(x > 0)", "once", Bound()),
    ],
)
def test_unary_temporal(text, op, bound):
    n = parse(text)
    assert isinstance(n, Temporal) and n.op == op and n.bound == bound


def test_binary_temporal_and_prev():
    u = parse("until[0:3](a > 0, b > 0)")
    assert isinstance(u, Binary) and u.op == "until" and u.bound == Bound(0, 3) and not u.past
    s = parse("since(a > 0, b > 0)")
    assert isinstance(s, Binary) and s.past
    p = parse("prev(x > 0)")
    assert isinstance(p, Prev)


def test_parenthesised_formula_vs_term():
    assert isinstance(parse("(a > 0)"), Compare)
    assert isinstance(parse("(a + 1) > 0"), Compare)
    assert isinstance(parse("(a > 0) and ((b + 1) * 2 < 3)"), And)


def test_true_false_negative_numbers_inf():
    assert parse("true") == BoolConst(True)
    n = parse("x > -1.5e0")
    assert n.right == Const(-1.5)
    assert parse("x < inf").right == Const(math.inf)
    assert isinstance(parse("-x < 0").left, Arith)


def test_round_trip_str():
    for text in [
        "always(a > 0.5 implies once(b > 0.5))",
        "eventually[0:1](a > 0.5) and eventually[0:1](b > 0.5)",
        "always(not (historically[0s:60s](f > 0.8) and elapsed_s >= 60))",
        "until[1:3](a > 0, b > 0) or since[0s:5s](c > 0, d > 0)",
        "prev(abs(x - 1) <= 2)",
        "always[2:inf](x != 1)",
    ]:
        n = parse(text)
        assert parse(str(n)) == n


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "x",
        "x + 1",
        "always(x > 1",
        "always[3:1](x > 0)",
        "always[0:1.5](x > 0)",
        "always[0s:5](x > 0)" if False else "always[1s:5](x > 0)",
        "x > 1 > 2",
        "x > 5s",
        "prev[0:1](x > 0)",
        "always > 1",
        "x $ 1",
        "until(a > 0)",
        "a > 0 b > 0",
        "always[x:1](a > 0)",
    ],
)
def test_parse_errors(bad):
    with pytest.raises(FormulaError):
        parse(bad)


def test_bound_validation_and_str():
    with pytest.raises(FormulaError):
        Bound(0, 1, "minutes")
    with pytest.raises(FormulaError):
        Bound(-1, 1)
    assert str(Bound(0, 60, "seconds")) == "[0s:60s]"
    assert str(Bound(1, math.inf)) == "[1:inf]"
    assert str(Bound(0.5, 1.5, "seconds")) == "[0.5s:1.5s]"
    assert Bound().unbounded


def test_parse_rejects_non_string():
    with pytest.raises(FormulaError):
        parse(None)  # type: ignore[arg-type]


def test_signal_node_str():
    assert str(Signal("x")) == "x"
    assert "not" in str(Not(Compare(">", Signal("x"), Const(0))))
