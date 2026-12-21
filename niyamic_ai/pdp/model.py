# SPDX-License-Identifier: Apache-2.0
"""Intents, conditions and static rules for the policy decision point.

An *intent* is the structured question an executor asks before acting::

    {"principal": "agent:executor", "on_behalf_of": "user:alice",
     "action": "rollout_undo", "resource": "deploy/checkout", "env": "prod",
     "context": {"severity": "SEV2", "error_budget_left": 0.3}}

The schema is strict on purpose. Top-level fields are identifiers (no spaces, at most
256 characters), and every ``context`` attribute must be declared in the policy with a
type. A prompt, a message or any other free text cannot be sent, so the decision never
depends on what a model was told.

Rules use Cedar-like semantics: ``forbid`` beats ``needs_approval`` beats ``permit``,
and with no matching rule the answer is ``deny``.
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

DECISIONS = ("allow", "needs_approval", "deny")
EFFECTS = ("permit", "approve", "forbid")
FIELDS = ("principal", "on_behalf_of", "action", "resource", "env")
TYPES = ("string", "number", "integer", "boolean")
OPS = ("not", "in", "not_in", "prefix", "gt", "gte", "lt", "lte")
RESERVED_CONTEXT = ("temporal_ok",)  # set by the PDP, never by the caller

_IDENT = re.compile(r"^[A-Za-z0-9_.:/@*-]{1,256}$")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_MAX_STRING = 128


class PolicyError(ValueError):
    """A policy file, or an intent, does not follow the schema."""


@dataclass(frozen=True)
class Attribute:
    """A declared ``context`` attribute."""

    name: str
    type: str
    enum: tuple[str, ...] = ()

    def check(self, value: Any) -> Any:
        where = f"context.{self.name}"
        if self.type == "boolean":
            if not isinstance(value, bool):
                raise PolicyError(f"{where} must be a boolean")
            return value
        if self.type in ("number", "integer"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise PolicyError(f"{where} must be a {self.type}")
            if not math.isfinite(value):
                raise PolicyError(f"{where} must be finite")
            if self.type == "integer" and float(value) != int(value):
                raise PolicyError(f"{where} must be an integer")
            return int(value) if self.type == "integer" else float(value)
        if not isinstance(value, str) or not _IDENT.match(value) or len(value) > _MAX_STRING:
            raise PolicyError(f"{where} must be an identifier-like string of at most "
                              f"{_MAX_STRING} characters (no spaces)")
        if self.enum and value not in self.enum:
            raise PolicyError(f"{where} must be one of {', '.join(self.enum)}")
        return value


@dataclass(frozen=True)
class Intent:
    """What an executor wants to do. Built with :meth:`from_dict`, which validates it."""

    principal: str
    action: str
    resource: str
    env: str = ""
    on_behalf_of: str = ""
    context: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], schema: Mapping[str, Attribute]) -> Intent:
        if not isinstance(data, Mapping):
            raise PolicyError("an intent is a JSON object")
        extra = set(data) - set(FIELDS) - {"context"}
        if extra:
            raise PolicyError(f"unknown intent fields: {', '.join(sorted(extra))} "
                              "(the PDP accepts structured facts only, never a prompt)")
        values: dict[str, str] = {}
        for name in FIELDS:
            v = data.get(name, "")
            required = name in ("principal", "action", "resource")
            if v in ("", None):
                if required:
                    raise PolicyError(f"intent.{name} is required")
                values[name] = ""
                continue
            if not isinstance(v, str) or not _IDENT.match(v):
                raise PolicyError(f"intent.{name} must be an identifier (letters, digits, "
                                  "_ . : / @ * -; no spaces; at most 256 characters)")
            values[name] = v
        raw = data.get("context") or {}
        if not isinstance(raw, Mapping):
            raise PolicyError("intent.context must be an object")
        context: dict[str, Any] = {}
        for k, v in raw.items():
            if k in RESERVED_CONTEXT:
                raise PolicyError(f"context.{k} is set by the PDP, not by the caller")
            if k not in schema:
                raise PolicyError(f"context.{k} is not declared in the policy schema")
            context[k] = schema[k].check(v)
        return cls(context=context, **values)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {f: getattr(self, f) for f in FIELDS if getattr(self, f)}
        out["context"] = dict(self.context)
        return out

    def get(self, key: str) -> Any:
        """A field or ``context.<name>`` value; ``None`` when absent."""
        if key.startswith("context."):
            return self.context.get(key[len("context."):])
        value = getattr(self, key, None)
        return value or None


# ----- conditions -----------------------------------------------------------------

@dataclass(frozen=True)
class Matcher:
    key: str
    op: str  # "eq" or one of OPS
    value: Any

    def matches(self, intent: Intent) -> bool:
        """A missing attribute never satisfies a condition, so unknown facts fail safe."""
        actual = intent.get(self.key)
        if actual is None:
            return False
        v = self.value
        if self.op == "eq":
            return actual == v
        if self.op == "not":
            return actual != v
        if self.op == "in":
            return actual in v
        if self.op == "not_in":
            return actual not in v
        if self.op == "prefix":
            return isinstance(actual, str) and actual.startswith(v)
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return False
        return {"gt": actual > v, "gte": actual >= v,
                "lt": actual < v, "lte": actual <= v}[self.op]

    def __str__(self) -> str:
        return f"{self.key} {self.op} {self.value!r}"


@dataclass(frozen=True)
class Condition:
    """All matchers must hold (an empty condition always holds)."""

    matchers: tuple[Matcher, ...] = ()

    def matches(self, intent: Intent) -> bool:
        return all(m.matches(intent) for m in self.matchers)

    @classmethod
    def parse(cls, raw: Any, where: str, schema: Mapping[str, Attribute]) -> Condition:
        if raw is None:
            return cls()
        if not isinstance(raw, Mapping):
            raise PolicyError(f"{where} must be a mapping of field to value")
        out = []
        for key, spec in raw.items():
            _check_key(key, where, schema)
            if isinstance(spec, Mapping):
                if len(spec) != 1:
                    raise PolicyError(f"{where}.{key}: use exactly one of {', '.join(OPS)}")
                ((op, value),) = spec.items()
                if op not in OPS:
                    raise PolicyError(f"{where}.{key}: unknown operator {op!r}")
                if op in ("in", "not_in") and not isinstance(value, list):
                    raise PolicyError(f"{where}.{key}.{op} takes a list")
                if op in ("gt", "gte", "lt", "lte") and (
                        isinstance(value, bool) or not isinstance(value, (int, float))):
                    raise PolicyError(f"{where}.{key}.{op} takes a number")
                if op == "prefix" and not isinstance(value, str):
                    raise PolicyError(f"{where}.{key}.prefix takes a string")
                out.append(Matcher(key, op, tuple(value) if isinstance(value, list) else value))
            elif isinstance(spec, list):
                out.append(Matcher(key, "in", tuple(spec)))
            else:
                out.append(Matcher(key, "eq", spec))
        return cls(tuple(out))


def _check_key(key: Any, where: str, schema: Mapping[str, Attribute]) -> None:
    if key in FIELDS:
        return
    if isinstance(key, str) and key.startswith("context."):
        name = key[len("context."):]
        if name in schema or name in RESERVED_CONTEXT:
            return
        raise PolicyError(f"{where}: {key} is not declared in the policy schema")
    raise PolicyError(f"{where}: unknown field {key!r} (use {', '.join(FIELDS)} or "
                      "context.<name>)")


# ----- static rules ---------------------------------------------------------------

@dataclass(frozen=True)
class Rule:
    id: str
    effect: str
    when: Condition
    unless: Condition
    reason: str = ""

    def applies(self, intent: Intent) -> bool:
        if not self.when.matches(intent):
            return False
        return not (self.unless.matchers and self.unless.matches(intent))


@dataclass(frozen=True)
class Match:
    """A rule that applied to an intent."""

    rule: str
    effect: str
    reason: str
    temporal: bool = False
    margin: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"rule": self.rule, "effect": self.effect, "reason": self.reason}
        if self.temporal:
            out["temporal"] = True
            out["margin"] = self.margin
        return out


def combine(matches: list[Match]) -> tuple[str, str]:
    """``forbid`` > ``approve`` > ``permit`` > default deny. Returns (decision, reason)."""
    for effect, decision in (("forbid", "deny"), ("approve", "needs_approval"),
                             ("permit", "allow")):
        hits = [m for m in matches if m.effect == effect]
        if hits:
            why = "; ".join(f"{m.rule}: {m.reason}" if m.reason else m.rule for m in hits)
            return decision, why
    return "deny", "no rule permits this action (default deny)"
