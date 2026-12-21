# SPDX-License-Identifier: Apache-2.0
"""The policy decision point: structured intent in, ``allow`` / ``needs_approval`` /
``deny`` out, with a reason, the policy version and an audit record.

The executor asks before every action. Only on ``allow`` should a secrets broker issue
a credential for that one action. After the action runs, the executor reports it with
:meth:`PolicyDecisionPoint.executed`, so temporal rules see it next time.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

from niyamic_ai.pdp.model import (
    EFFECTS,
    TYPES,
    Attribute,
    Condition,
    Intent,
    Match,
    PolicyError,
    Rule,
    combine,
)
from niyamic_ai.pdp.temporal import EventStream, TemporalResult, TemporalSpec, evaluate
from niyamic_ai.trace import TraceWriter

_NAME_KEYS = {"name", "version", "description", "schema", "rules", "temporal"}


# ----- policies -------------------------------------------------------------------

class PolicyBackend(Protocol):
    """Anything that can decide on an intent. ``temporal`` is the PDP's temporal check;
    ``context["temporal_ok"]`` carries its outcome for backends that only take input."""

    name: str
    version: str
    schema: Mapping[str, Attribute]
    temporal: TemporalSpec | None

    def decide(self, intent: Intent, temporal: TemporalResult) -> tuple[str, str, list[Match]]:
        ...


@dataclass
class Policy:
    """A native policy loaded from YAML (see ``examples/pdp/policy.yaml``)."""

    name: str
    version: str
    schema: dict[str, Attribute]
    rules: tuple[Rule, ...]
    temporal: TemporalSpec | None = None
    description: str = ""

    @classmethod
    def load(cls, path: str | Path) -> Policy:
        text = Path(path).read_text("utf-8")
        return cls.from_dict(yaml.safe_load(text) or {}, source=text)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], source: str | None = None) -> Policy:
        if not isinstance(raw, Mapping):
            raise PolicyError("a policy is a YAML mapping")
        extra = set(raw) - _NAME_KEYS
        if extra:
            raise PolicyError(f"unknown policy keys: {', '.join(sorted(extra))}")
        name = str(raw.get("name") or "policy")
        schema: dict[str, Attribute] = {}
        for attr, spec in ((raw.get("schema") or {}).get("context") or {}).items():
            spec = spec if isinstance(spec, Mapping) else {"type": spec}
            typ = spec.get("type")
            if typ not in TYPES:
                raise PolicyError(f"schema.context.{attr}.type must be one of {', '.join(TYPES)}")
            if attr == "temporal_ok":
                raise PolicyError("schema.context.temporal_ok is reserved for the PDP")
            enum = tuple(spec.get("enum") or ())
            schema[attr] = Attribute(attr, typ, enum)
        rules = []
        seen: set[str] = set()
        for i, r in enumerate(raw.get("rules") or ()):
            where = f"rules[{i}]"
            if not isinstance(r, Mapping):
                raise PolicyError(f"{where} must be a mapping")
            rid = r.get("id")
            if not rid or rid in seen:
                raise PolicyError(f"{where}: needs a unique id")
            seen.add(rid)
            effect = r.get("effect")
            if effect not in EFFECTS:
                raise PolicyError(f"{where}.effect must be one of {', '.join(EFFECTS)}")
            extra = set(r) - {"id", "effect", "when", "unless", "reason"}
            if extra:
                raise PolicyError(f"{where}: unknown keys {', '.join(sorted(extra))}")
            rules.append(Rule(rid, effect, Condition.parse(r.get("when"), f"{where}.when", schema),
                              Condition.parse(r.get("unless"), f"{where}.unless", schema),
                              str(r.get("reason", ""))))
        temporal = TemporalSpec.parse(raw.get("temporal"), schema)
        digest = hashlib.sha256(
            (source if source is not None else json.dumps(raw, sort_keys=True, default=str))
            .encode()).hexdigest()[:12]
        version = f"{raw['version']}+{digest}" if raw.get("version") else digest
        return cls(name, version, schema, tuple(rules), temporal,
                   str(raw.get("description", "")))

    def decide(self, intent: Intent, temporal: TemporalResult) -> tuple[str, str, list[Match]]:
        matches = [Match(r.id, r.effect, r.reason) for r in self.rules if r.applies(intent)]
        matches += temporal.matches
        decision, reason = combine(matches)
        return decision, reason, matches


@dataclass
class OpaPolicy:
    """Ask an Open Policy Agent server instead of the native rules.

    The input is the intent plus ``context.temporal_ok`` and the temporal details, so
    Rego can combine single-request rules with the PDP's temporal check. The rule at
    ``path`` must return ``"allow"``, ``"deny"``, ``"needs_approval"`` or
    ``"approve_required"``. Any error, timeout or other value is a deny.
    """

    url: str  # e.g. http://127.0.0.1:8181
    path: str  # e.g. agent/actions/decision
    schema: dict[str, Attribute] = field(default_factory=dict)
    temporal: TemporalSpec | None = None
    name: str = "opa"
    version: str = ""
    timeout_s: float = 0.5

    def __post_init__(self) -> None:
        if not self.version:
            self.version = f"opa:{self.path}"

    def decide(self, intent: Intent, temporal: TemporalResult) -> tuple[str, str, list[Match]]:
        payload = intent.to_dict()
        payload["context"] = {**payload["context"], "temporal_ok": temporal.ok}
        payload["temporal"] = temporal.checked
        body = json.dumps({"input": payload}).encode()
        url = f"{self.url.rstrip('/')}/v1/data/{self.path.strip('/')}"
        req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310
                result = json.loads(resp.read()).get("result")
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            return "deny", f"OPA unavailable ({type(e).__name__}); failing closed", []
        mapped = {"allow": "allow", "deny": "deny", "needs_approval": "needs_approval",
                  "approve_required": "needs_approval"}.get(str(result))
        matches = list(temporal.matches)
        if mapped is None:
            return "deny", f"OPA returned {result!r}; failing closed", matches
        if temporal.matches:  # a temporal forbid still wins over whatever OPA said
            decision, reason = combine(matches + [Match(self.path, _effect(mapped), "OPA")])
            return decision, reason, matches
        return mapped, f"OPA {self.path} = {result}", matches


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _effect(decision: str) -> str:
    return {"allow": "permit", "needs_approval": "approve", "deny": "forbid"}[decision]


# ----- the PDP --------------------------------------------------------------------

@dataclass
class PDPDecision:
    decision: str
    reason: str
    intent: Intent
    matches: list[Match]
    temporal: list[dict[str, Any]]
    temporal_ok: bool
    policy: dict[str, str]
    decision_id: str
    shadow: dict[str, Any] | None = None
    record_hash: str | None = None
    latency_ms: float = 0.0

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"

    def to_dict(self) -> dict[str, Any]:
        out = {"decision_id": self.decision_id, "decision": self.decision,
               "reason": self.reason, "intent": self.intent.to_dict(),
               "matched": [m.to_dict() for m in self.matches], "temporal": self.temporal,
               "temporal_ok": self.temporal_ok, "policy": self.policy,
               "latency_ms": round(self.latency_ms, 3)}
        if self.shadow is not None:
            out["shadow"] = self.shadow
        if self.record_hash:
            out["record_hash"] = self.record_hash
        return out


class PolicyDecisionPoint:
    """Decide on intents with ``policy``; optionally evaluate ``shadow`` alongside it.

    ``shadow`` is a candidate policy: it sees every request and its decision is logged
    (with whether it agrees), but it never changes the answer. Run a new policy this way
    before it enforces.
    """

    def __init__(self, policy: Policy | PolicyBackend, *, audit: TraceWriter | None = None,
                 shadow: Policy | PolicyBackend | None = None,
                 stream: EventStream | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.policy = policy
        self.shadow = shadow
        self.audit = audit
        horizons = [p.temporal.horizon_s for p in (policy, shadow) if p and p.temporal]
        self.stream = stream or EventStream(max(horizons, default=3600.0))
        self.clock = clock

    def intent(self, data: Mapping[str, Any] | Intent) -> Intent:
        if isinstance(data, Intent):
            return data
        return Intent.from_dict(data, self.policy.schema)

    def decide(self, data: Mapping[str, Any] | Intent, t: float | None = None) -> PDPDecision:
        t0 = time.perf_counter()
        t = self.clock() if t is None else t
        try:
            intent = self.intent(data)
        except PolicyError as e:
            # Audit the refusal, but never the request body: it may hold a prompt.
            if self.audit is not None:
                self.audit.append("pdp_rejected", {
                    "error": str(e), "t": t,
                    "policy": {"name": self.policy.name, "version": self.policy.version},
                }, ts=_now())
            raise
        tres = self._temporal(self.policy, intent, t)
        decision, reason, matches = self._ask(self.policy, intent, tres)
        shadow = None
        if self.shadow is not None:
            try:
                s_intent = Intent.from_dict(intent.to_dict(), self.shadow.schema)
                s_tres = self._temporal(self.shadow, s_intent, t)
                s_dec, s_reason, _ = self._ask(self.shadow, s_intent, s_tres)
            except PolicyError as e:
                s_dec, s_reason = "deny", f"shadow policy rejected the intent: {e}"
            shadow = {"policy": {"name": self.shadow.name, "version": self.shadow.version},
                      "decision": s_dec, "reason": s_reason, "agrees": s_dec == decision}
        d = PDPDecision(decision, reason, intent, matches, tres.checked, tres.ok,
                        {"name": self.policy.name, "version": self.policy.version},
                        uuid.uuid4().hex, shadow, latency_ms=(time.perf_counter() - t0) * 1000)
        if self.audit is not None:
            rec = self.audit.append("pdp_decision", {**d.to_dict(), "t": t}, ts=_now())
            d.record_hash = rec["hash"]
        return d

    def executed(self, data: Mapping[str, Any] | Intent, t: float | None = None,
                 decision_id: str | None = None) -> None:
        """Report an action that ran, so temporal rules count it."""
        t = self.clock() if t is None else t
        intent = self.intent(data)
        self.stream.record(intent, t)
        if self.audit is not None:
            self.audit.append("pdp_executed", {"intent": intent.to_dict(), "t": t,
                                               "decision_id": decision_id}, ts=_now())

    def observe(self, metrics: Mapping[str, float], t: float | None = None,
                tags: Mapping[str, str] | None = None) -> None:
        """Add a metric sample (for example the error rate of one resource)."""
        self.stream.observe(metrics, self.clock() if t is None else t, tags)

    def _temporal(self, policy: Any, intent: Intent, t: float) -> TemporalResult:
        if policy.temporal is None:
            return TemporalResult([], [])
        return evaluate(policy.temporal, self.stream, intent, t)

    @staticmethod
    def _ask(policy: Any, intent: Intent, tres: TemporalResult) -> tuple[str, str, list[Match]]:
        return policy.decide(intent, tres)
