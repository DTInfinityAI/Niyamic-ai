# SPDX-License-Identifier: Apache-2.0
"""Rule model, compiler, validator and linter."""

from __future__ import annotations

import hashlib
import json
import re
import string
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from niyamic_ai.core.formula import Binary, FormulaError, Node, Temporal, parse, signals_of
from niyamic_ai.core.monitor import BUILTIN_SIGNALS, OnlineMonitor

ACTIONS = ("block", "rewrite", "alert", "handoff")
SEVERITIES = ("info", "low", "medium", "high", "critical")
_ID = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_FIELDS = {
    "id",
    "description",
    "signals",
    "formula",
    "thresholds",
    "severity",
    "action",
    "hard_block",
    "remedy",
    "tags",
    "version",
}


class RuleError(ValueError):
    """A rule is malformed. ``problems`` lists every issue found."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Rule:
    id: str
    description: str
    signals: tuple[str, ...]
    formula: str
    thresholds: Mapping[str, float] = field(default_factory=dict)
    severity: str = "medium"
    action: str = "alert"
    hard_block: bool = False
    remedy: str = ""  # what the agent should do instead, in plain words
    tags: tuple[str, ...] = ()
    version: str = "1"
    source: str = ""  # file the rule came from

    @classmethod
    def from_dict(cls, data: Mapping, source: str = "") -> Rule:
        problems = validate(data)
        if problems:
            where = f"{source}: " if source else ""
            raise RuleError([where + p for p in problems])
        return cls(
            id=data["id"],
            description=data["description"].strip(),
            signals=tuple(data["signals"]),
            formula=data["formula"].strip(),
            thresholds=dict(data.get("thresholds") or {}),
            severity=data.get("severity", "medium"),
            action=data.get("action", "alert"),
            hard_block=bool(data.get("hard_block", False)),
            remedy=str(data.get("remedy", "")).strip(),
            tags=tuple(data.get("tags") or ()),
            version=str(data.get("version", "1")),
            source=source,
        )

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "description": self.description,
            "signals": list(self.signals),
            "formula": self.formula,
            "thresholds": dict(self.thresholds),
            "severity": self.severity,
            "action": self.action,
            "hard_block": self.hard_block,
            "version": self.version,
        }
        if self.remedy:
            d["remedy"] = self.remedy
        if self.tags:
            d["tags"] = list(self.tags)
        return d

    @property
    def digest(self) -> str:
        """SHA-256 of the rule's canonical JSON; recorded in every decision record."""
        blob = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()


@dataclass(frozen=True)
class CompiledRule:
    rule: Rule
    text: str  # formula with thresholds filled in
    node: Node


def _fill(formula: str, thresholds: Mapping[str, float]) -> str:
    names = {f for _, f, _, _ in string.Formatter().parse(formula) if f}
    missing = names - set(thresholds)
    if missing:
        raise RuleError([f"formula uses undefined thresholds {sorted(missing)}"])
    return formula.format_map({k: f"{float(v):g}" for k, v in thresholds.items()})


def compile_rule(rule: Rule) -> CompiledRule:
    """Fill thresholds and parse the formula. Raises :class:`RuleError`."""
    text = _fill(rule.formula, rule.thresholds)
    try:
        node = parse(text)
    except FormulaError as e:
        raise RuleError([f"{rule.id}: {e}"]) from e
    used = signals_of(node) - BUILTIN_SIGNALS
    undeclared = used - set(rule.signals)
    if undeclared:
        raise RuleError([f"{rule.id}: formula reads undeclared signals {sorted(undeclared)}"])
    return CompiledRule(rule, text, node)


def validate(data: object) -> list[str]:
    """Structural checks on a raw rule mapping. Returns a list of problems."""
    if not isinstance(data, Mapping):
        return ["a rule must be a mapping"]
    p: list[str] = []
    for key in ("id", "description", "signals", "formula"):
        if key not in data:
            p.append(f"missing {key!r}")
    unknown = set(data) - _FIELDS
    if unknown:
        p.append(f"unknown fields {sorted(unknown)}")
    rid = data.get("id")
    if rid is not None and (not isinstance(rid, str) or not _ID.match(rid)):
        p.append(f"id {rid!r} must be lower-case letters, digits, '_', '.', '-'")
    desc = data.get("description")
    if desc is not None and (not isinstance(desc, str) or not desc.strip()):
        p.append("description must be non-empty text")
    sigs = data.get("signals")
    if sigs is not None and (
        not isinstance(sigs, list) or not sigs or not all(isinstance(s, str) for s in sigs)
    ):
        p.append("signals must be a non-empty list of names")
    elif sigs and set(sigs) & BUILTIN_SIGNALS:
        p.append(f"{sorted(set(sigs) & BUILTIN_SIGNALS)} are built in; do not declare them")
    if "formula" in data and not isinstance(data["formula"], str):
        p.append("formula must be text")
    th = data.get("thresholds") or {}
    if not isinstance(th, Mapping) or not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) for v in th.values()
    ):
        p.append("thresholds must map names to numbers")
    if data.get("severity", "medium") not in SEVERITIES:
        p.append(f"severity must be one of {SEVERITIES}")
    if data.get("action", "alert") not in ACTIONS:
        p.append(f"action must be one of {ACTIONS}")
    if "hard_block" in data and not isinstance(data["hard_block"], bool):
        p.append("hard_block must be true or false")
    if not p and isinstance(data.get("formula"), str):
        try:
            compile_rule(
                Rule(
                    id=data["id"],
                    description=data["description"],
                    signals=tuple(data["signals"]),
                    formula=data["formula"],
                    thresholds=dict(th),
                )
            )
        except RuleError as e:
            p.extend(e.problems)
    return p


def _walk(node: Node, depth_in_unbounded_future: int = 0):
    yield node, depth_in_unbounded_future
    inside = (isinstance(node, (Temporal, Binary)) and not node.past
              and node.bound.hi == float("inf"))
    for c in node.children():
        yield from _walk(c, depth_in_unbounded_future + (1 if inside else 0))


def lint(rules: Iterable[Rule], defined_signals: Iterable[str] | None = None) -> list[str]:
    """Warnings that do not stop a rule from running but deserve a look.

    * signals not defined by the signal catalogue (``defined_signals``);
    * declared signals the formula never reads;
    * thresholds never used;
    * unbounded future operators nested inside another (they can never become
      final, and they cost a pass over the trace on every turn);
    * duplicate rule ids;
    * hard blocks whose action is only ``alert``.
    """
    out: list[str] = []
    seen: set[str] = set()
    defined = set(defined_signals) if defined_signals is not None else None
    for r in rules:
        if r.id in seen:
            out.append(f"{r.id}: duplicate rule id")
        seen.add(r.id)
        try:
            c = compile_rule(r)
        except RuleError as e:
            out.extend(e.problems)
            continue
        if defined is not None:
            undefined = set(r.signals) - defined
            if undefined:
                out.append(f"{r.id}: signals {sorted(undefined)} are not defined by any provider")
        unused = set(r.signals) - signals_of(c.node)
        if unused:
            out.append(f"{r.id}: declared signals {sorted(unused)} are not used")
        names = {f for _, f, _, _ in string.Formatter().parse(r.formula) if f}
        extra = set(r.thresholds) - names
        if extra:
            out.append(f"{r.id}: thresholds {sorted(extra)} are not used")
        for n, depth in _walk(c.node):
            if (
                depth >= 1
                and isinstance(n, (Temporal, Binary))
                and not n.past
                and n.bound.hi == float("inf")
            ):
                out.append(f"{r.id}: unbounded {n.op} nested in an unbounded future operator")
                break
        if r.hard_block and r.action == "alert":
            out.append(f"{r.id}: hard_block rule only alerts; use block or handoff")
    return out


def load_rules(path: str | Path) -> list[Rule]:
    """Load rules from a YAML file or from every ``*.yaml``/``*.yml`` in a folder."""
    path = Path(path)
    files = (
        sorted([*path.glob("*.yaml"), *path.glob("*.yml")]) if path.is_dir() else [path]
    )
    if not files:
        raise RuleError([f"no rule files in {path}"])
    rules: list[Rule] = []
    for f in files:
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        items = data["rules"] if isinstance(data, Mapping) and "rules" in data else [data]
        for item in items:
            rules.append(Rule.from_dict(item, source=str(f)))
    ids = [r.id for r in rules]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise RuleError([f"duplicate rule ids {dupes}"])
    return rules


@dataclass
class RulePack:
    """A set of compiled rules that can make a fresh :class:`OnlineMonitor`."""

    rules: list[CompiledRule]
    name: str = "rules"

    @classmethod
    def from_rules(cls, rules: Iterable[Rule], name: str = "rules") -> RulePack:
        return cls([compile_rule(r) for r in rules], name)

    @property
    def signals(self) -> set[str]:
        out: set[str] = set()
        for c in self.rules:
            out |= set(c.rule.signals)
        return out

    def by_id(self, rid: str) -> CompiledRule:
        for c in self.rules:
            if c.rule.id == rid:
                return c
        raise KeyError(rid)

    def monitor(self) -> OnlineMonitor:
        return OnlineMonitor({c.rule.id: c.node for c in self.rules})

    @property
    def digest(self) -> str:
        h = hashlib.sha256()
        for c in sorted(self.rules, key=lambda c: c.rule.id):
            h.update(c.rule.digest.encode())
        return h.hexdigest()


def load_pack(path: str | Path, name: str | None = None) -> RulePack:
    p = Path(path)
    return RulePack.from_rules(load_rules(p), name or p.stem)
