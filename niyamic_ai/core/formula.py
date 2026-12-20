# SPDX-License-Identifier: Apache-2.0
"""Parse STL formulas written in Niyamic-ai's text syntax.

The syntax is the one the existing ``stl_specs`` files use (``always(x <= 1)``,
``implies``, comparisons), extended with bounds in turns or seconds and with past
operators::

    always(account_detail_shared > 0.5 implies once(identity_verified > 0.5))
    eventually[0:1](ai_disclosed > 0.5)
    historically[0s:60s](frustration > 0.8)
    until[0:3](waiting > 0.5, answered > 0.5)

Operators
    Future:  ``always``, ``eventually``, ``until(phi, psi)``
    Past:    ``historically``, ``once``, ``since(phi, psi)``, ``prev``
    Boolean: ``not``, ``and``, ``or``, ``implies`` (also ``->``), ``true``, ``false``
    Atoms:   comparisons ``< <= > >= == !=`` between arithmetic terms over signal
             names and numbers (``+ - * /``, ``abs(...)``)

Bounds are ``[a:b]`` in turns (integers) or ``[as:bs]`` in seconds. ``b`` may be
``inf``. A missing bound means ``[0:inf]``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

__all__ = [
    "Bound",
    "Node",
    "Const",
    "Signal",
    "Arith",
    "Abs",
    "Compare",
    "BoolConst",
    "Not",
    "And",
    "Or",
    "Implies",
    "Temporal",
    "Binary",
    "Prev",
    "FormulaError",
    "parse",
    "signals_of",
]

FUTURE_UNARY = {"always", "eventually"}
PAST_UNARY = {"historically", "once"}
BINARY_TEMPORAL = {"until", "since"}
KEYWORDS = (
    FUTURE_UNARY
    | PAST_UNARY
    | BINARY_TEMPORAL
    | {"prev", "not", "and", "or", "implies", "true", "false", "abs", "inf"}
)
ALIASES = {"G": "always", "F": "eventually", "H": "historically", "O": "once", "P": "once"}


class FormulaError(ValueError):
    """The formula text could not be parsed."""


@dataclass(frozen=True)
class Bound:
    """A time window ``[lo, hi]`` in turns or seconds."""

    lo: float = 0.0
    hi: float = math.inf
    unit: str = "turns"  # "turns" or "seconds"

    def __post_init__(self) -> None:
        if self.unit not in ("turns", "seconds"):
            raise FormulaError(f"unknown bound unit {self.unit!r}")
        if self.lo < 0 or self.hi < self.lo:
            raise FormulaError(f"bad bound [{self.lo}:{self.hi}]")
        if self.unit == "turns" and (
            self.lo != int(self.lo) or (self.hi != math.inf and self.hi != int(self.hi))
        ):
            raise FormulaError("turn bounds must be whole numbers")

    @property
    def unbounded(self) -> bool:
        return self.lo == 0 and self.hi == math.inf

    def __str__(self) -> str:
        suffix = "s" if self.unit == "seconds" else ""

        def fmt(v: float) -> str:
            if v == math.inf:
                return "inf"
            return f"{int(v)}" if v == int(v) else f"{v:g}"

        return f"[{fmt(self.lo)}{suffix}:{fmt(self.hi)}{suffix if self.hi != math.inf else ''}]"


@dataclass(frozen=True)
class Node:
    """Base class of formula and term nodes."""

    def children(self) -> tuple[Node, ...]:
        return ()


# ----- arithmetic terms -----------------------------------------------------------


@dataclass(frozen=True)
class Const(Node):
    value: float

    def __str__(self) -> str:
        return f"{self.value:g}"


@dataclass(frozen=True)
class Signal(Node):
    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class Arith(Node):
    op: str  # + - * /
    left: Node
    right: Node

    def children(self) -> tuple[Node, ...]:
        return (self.left, self.right)

    def __str__(self) -> str:
        return f"({self.left} {self.op} {self.right})"


@dataclass(frozen=True)
class Abs(Node):
    arg: Node

    def children(self) -> tuple[Node, ...]:
        return (self.arg,)

    def __str__(self) -> str:
        return f"abs({self.arg})"


# ----- formulas -------------------------------------------------------------------


@dataclass(frozen=True)
class Compare(Node):
    op: str  # < <= > >= == !=
    left: Node
    right: Node

    def children(self) -> tuple[Node, ...]:
        return (self.left, self.right)

    def __str__(self) -> str:
        return f"{self.left} {self.op} {self.right}"


@dataclass(frozen=True)
class BoolConst(Node):
    value: bool

    def __str__(self) -> str:
        return "true" if self.value else "false"


@dataclass(frozen=True)
class Not(Node):
    arg: Node

    def children(self) -> tuple[Node, ...]:
        return (self.arg,)

    def __str__(self) -> str:
        return f"not ({self.arg})"


@dataclass(frozen=True)
class And(Node):
    args: tuple[Node, ...]

    def children(self) -> tuple[Node, ...]:
        return self.args

    def __str__(self) -> str:
        return " and ".join(f"({a})" for a in self.args)


@dataclass(frozen=True)
class Or(Node):
    args: tuple[Node, ...]

    def children(self) -> tuple[Node, ...]:
        return self.args

    def __str__(self) -> str:
        return " or ".join(f"({a})" for a in self.args)


@dataclass(frozen=True)
class Implies(Node):
    left: Node
    right: Node

    def children(self) -> tuple[Node, ...]:
        return (self.left, self.right)

    def __str__(self) -> str:
        return f"({self.left}) implies ({self.right})"


@dataclass(frozen=True)
class Temporal(Node):
    """``always``, ``eventually``, ``historically`` or ``once`` over a window."""

    op: str
    arg: Node
    bound: Bound = field(default_factory=Bound)

    def children(self) -> tuple[Node, ...]:
        return (self.arg,)

    @property
    def past(self) -> bool:
        return self.op in PAST_UNARY

    def __str__(self) -> str:
        b = "" if self.bound.unbounded and self.bound.unit == "turns" else str(self.bound)
        return f"{self.op}{b}({self.arg})"


@dataclass(frozen=True)
class Binary(Node):
    """``until(phi, psi)`` or ``since(phi, psi)`` over a window."""

    op: str
    left: Node
    right: Node
    bound: Bound = field(default_factory=Bound)

    def children(self) -> tuple[Node, ...]:
        return (self.left, self.right)

    @property
    def past(self) -> bool:
        return self.op == "since"

    def __str__(self) -> str:
        b = "" if self.bound.unbounded and self.bound.unit == "turns" else str(self.bound)
        return f"{self.op}{b}({self.left}, {self.right})"


@dataclass(frozen=True)
class Prev(Node):
    """The value of ``arg`` at the previous turn (false at the first turn)."""

    arg: Node

    def children(self) -> tuple[Node, ...]:
        return (self.arg,)

    def __str__(self) -> str:
        return f"prev({self.arg})"


TERM_NODES = (Const, Signal, Arith, Abs)


def signals_of(node: Node) -> set[str]:
    """Every signal name a formula reads."""
    out: set[str] = set()
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, Signal):
            out.add(n.name)
        stack.extend(n.children())
    return out


# ----- lexer ----------------------------------------------------------------------

_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<num>\d+(?:\.\d*)?(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)(?P<unit>s(?![A-Za-z0-9_]))?"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_.]*)"
    r"|(?P<op><=|>=|==|!=|->|&&|\|\||[<>()\[\]:,+\-*/!&|])"
    r")"
)


@dataclass(frozen=True)
class _Tok:
    kind: str  # num, name, op, end
    text: str
    pos: int
    seconds: bool = False


def _lex(text: str) -> list[_Tok]:
    toks: list[_Tok] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise FormulaError(f"unexpected character {text[pos]!r} at {pos}")
        if m.group("num") is not None:
            toks.append(_Tok("num", m.group("num"), m.start("num"), bool(m.group("unit"))))
        elif m.group("name") is not None:
            toks.append(_Tok("name", m.group("name"), m.start("name")))
        else:
            toks.append(_Tok("op", m.group("op"), m.start("op")))
        pos = m.end()
    toks.append(_Tok("end", "", len(text)))
    return toks


# ----- parser ---------------------------------------------------------------------

_CMP = {"<", "<=", ">", ">=", "==", "!="}


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.toks = _lex(text)
        self.i = 0

    # helpers
    def peek(self, k: int = 0) -> _Tok:
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self) -> _Tok:
        t = self.toks[self.i]
        self.i += 1
        return t

    def accept(self, text: str) -> bool:
        if self.peek().kind in ("op", "name") and self.peek().text == text:
            self.i += 1
            return True
        return False

    def expect(self, text: str) -> None:
        if not self.accept(text):
            t = self.peek()
            raise FormulaError(f"expected {text!r} at {t.pos}, found {t.text or 'end'!r}")

    def fail(self, msg: str) -> FormulaError:
        return FormulaError(f"{msg} at {self.peek().pos} in {self.text!r}")

    # grammar
    def parse(self) -> Node:
        node = self.implies()
        if self.peek().kind != "end":
            raise self.fail(f"unexpected {self.peek().text!r}")
        return node

    def implies(self) -> Node:
        left = self.disjunction()
        if self.accept("implies") or self.accept("->"):
            return Implies(left, self.implies())
        return left

    def disjunction(self) -> Node:
        args = [self.conjunction()]
        while self.accept("or") or self.accept("||") or self.accept("|"):
            args.append(self.conjunction())
        return args[0] if len(args) == 1 else Or(tuple(args))

    def conjunction(self) -> Node:
        args = [self.unary()]
        while self.accept("and") or self.accept("&&") or self.accept("&"):
            args.append(self.unary())
        return args[0] if len(args) == 1 else And(tuple(args))

    def unary(self) -> Node:
        if self.accept("not") or self.accept("!"):
            return Not(self.unary())
        t = self.peek()
        if t.kind == "name":
            op = ALIASES.get(t.text, t.text)
            nxt = self.peek(1)
            if op in FUTURE_UNARY | PAST_UNARY | BINARY_TEMPORAL | {"prev"} and (
                nxt.text in ("(", "[")
            ):
                self.next()
                bound = self.bound() if self.peek().text == "[" else Bound()
                self.expect("(")
                if op in BINARY_TEMPORAL:
                    left = self.implies()
                    self.expect(",")
                    right = self.implies()
                    self.expect(")")
                    return Binary(op, left, right, bound)
                arg = self.implies()
                self.expect(")")
                if op == "prev":
                    if not bound.unbounded:
                        raise self.fail("prev takes no bound")
                    return Prev(arg)
                return Temporal(op, arg, bound)
            if t.text in ("true", "false"):
                self.next()
                return BoolConst(t.text == "true")
        if t.text == "(":
            # Either a parenthesised formula or a comparison whose left side starts
            # with "(". Try the comparison first, then fall back.
            save = self.i
            try:
                return self.comparison()
            except FormulaError:
                self.i = save
            self.expect("(")
            node = self.implies()
            self.expect(")")
            return node
        return self.comparison()

    def comparison(self) -> Node:
        left = self.arith()
        t = self.peek()
        if t.kind == "op" and t.text in _CMP:
            self.next()
            right = self.arith()
            nxt = self.peek()
            if nxt.kind == "op" and nxt.text in _CMP:
                raise self.fail("chained comparisons are not supported; use 'and'")
            return Compare(t.text, left, right)
        raise self.fail("expected a comparison")

    def arith(self) -> Node:
        node = self.term()
        while self.peek().text in ("+", "-") and self.peek().kind == "op":
            op = self.next().text
            node = Arith(op, node, self.term())
        return node

    def term(self) -> Node:
        node = self.factor()
        while self.peek().text in ("*", "/") and self.peek().kind == "op":
            op = self.next().text
            node = Arith(op, node, self.factor())
        return node

    def factor(self) -> Node:
        t = self.peek()
        if t.kind == "op" and t.text == "-":
            self.next()
            inner = self.factor()
            if isinstance(inner, Const):
                return Const(-inner.value)
            return Arith("-", Const(0.0), inner)
        if t.kind == "num":
            self.next()
            if t.seconds:
                raise self.fail("a seconds suffix is only allowed in bounds")
            return Const(float(t.text))
        if t.kind == "name":
            if t.text == "abs" and self.peek(1).text == "(":
                self.next()
                self.expect("(")
                arg = self.arith()
                self.expect(")")
                return Abs(arg)
            if t.text == "inf":
                self.next()
                return Const(math.inf)
            if t.text in KEYWORDS or t.text in ALIASES and self.peek(1).text in ("(", "["):
                raise self.fail(f"{t.text!r} cannot be used as a signal name")
            self.next()
            return Signal(t.text)
        if t.text == "(":
            self.next()
            node = self.arith()
            self.expect(")")
            return node
        raise self.fail(f"unexpected {t.text or 'end'!r}")

    def bound(self) -> Bound:
        self.expect("[")
        lo, lo_s = self.bound_value()
        self.expect(":")
        hi, hi_s = self.bound_value()
        self.expect("]")
        if hi == math.inf:
            hi_s = lo_s
        if lo_s != hi_s:
            if lo == 0 and not lo_s:
                lo_s = hi_s  # [0:60s] reads as seconds
            else:
                raise self.fail("both ends of a bound must use the same unit")
        return Bound(lo, hi, "seconds" if lo_s else "turns")

    def bound_value(self) -> tuple[float, bool]:
        t = self.next()
        if t.kind == "num":
            return float(t.text), t.seconds
        if t.kind == "name" and t.text == "inf":
            return math.inf, False
        raise FormulaError(f"expected a number in bound at {t.pos}")


def parse(text: str) -> Node:
    """Parse a formula. Raises :class:`FormulaError` with a position on bad input."""
    if not isinstance(text, str) or not text.strip():
        raise FormulaError("empty formula")
    node = _Parser(text).parse()
    if isinstance(node, TERM_NODES):
        raise FormulaError("a formula must be a comparison or a temporal/boolean formula")
    return node
