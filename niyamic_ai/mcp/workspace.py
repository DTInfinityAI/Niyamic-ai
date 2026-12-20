# SPDX-License-Identifier: Apache-2.0
"""On-disk state of an MCP server: drafted and approved ODDs, specs, the policy allowlist.

Everything lives under ``<root>/.niyamic-ai/`` so a server can be restarted without losing work::

    .niyamic-ai/mcp/odds/<odd_id>.yaml           drafted or validated ODD (immutable)
    .niyamic-ai/mcp/odds/<odd_id>.approved.yaml  the same ODD after a human approved it
    .niyamic-ai/mcp/odds/<odd_id>.approval.json  who approved it, when, and its digest
    .niyamic-ai/mcp/specs/<specs_id>.yaml        validated STL specs (immutable)
    .niyamic-ai/jobs/                            job database and per-job directories
    .niyamic-ai/envs/<hash>/                     environment bundles

Ids are content hashes, so storing the same document twice gives the same id.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from niyamic_ai.ledger import sha256_of

ID_PATTERN = re.compile(r"^[0-9a-f]{16}$")


class WorkspaceError(ValueError):
    """Unknown id, bad reference or refused request."""


def content_id(doc: Any) -> str:
    return sha256_of(doc)[:16]


def _check_id(kind: str, value: str) -> str:
    if not isinstance(value, str) or not ID_PATTERN.match(value):
        raise WorkspaceError(f"{kind} must be a 16-character hex id, got {value!r}")
    return value


@dataclass
class PolicyEntry:
    """A policy the server may run: registered by a human in ``policies.yaml``."""

    name: str
    factory: str
    args: dict[str, Any] = field(default_factory=dict)
    version: str = ""
    description: str = ""


class Workspace:
    def __init__(self, root: str | Path, *, policies_file: str | Path | None = None):
        self.root = Path(root).resolve()
        self.dir = self.root / ".niyamic-ai"
        self.odds = self.dir / "mcp" / "odds"
        self.specs = self.dir / "mcp" / "specs"
        self.jobs = self.dir / "jobs"
        self.envs = self.dir / "envs"
        for d in (self.odds, self.specs, self.jobs, self.envs):
            d.mkdir(parents=True, exist_ok=True)
        self.policies_file = Path(policies_file) if policies_file else self.root / "policies.yaml"

    # --- ODDs -----------------------------------------------------------------------

    def put_odd(self, doc: dict[str, Any]) -> str:
        odd_id = content_id(doc)
        path = self.odds / f"{odd_id}.yaml"
        if not path.exists():
            path.write_text(yaml.safe_dump(doc, sort_keys=False), "utf-8")
        return odd_id

    def odd_path(self, odd_id: str, *, approved: bool = False) -> Path:
        _check_id("odd_id", odd_id)
        path = self.odds / (f"{odd_id}.approved.yaml" if approved else f"{odd_id}.yaml")
        if not path.is_file():
            what = "approved ODD" if approved else "ODD"
            raise WorkspaceError(f"no {what} {odd_id}")
        return path

    def get_odd(self, odd_id: str, *, approved: bool = False) -> dict[str, Any]:
        return yaml.safe_load(self.odd_path(odd_id, approved=approved).read_text("utf-8"))

    def is_approved(self, odd_id: str) -> bool:
        _check_id("odd_id", odd_id)
        return (self.odds / f"{odd_id}.approved.yaml").is_file()

    def approve_odd(self, odd_id: str, approved_doc: dict[str, Any], record: dict[str, Any]
                    ) -> None:
        (self.odds / f"{odd_id}.approved.yaml").write_text(
            yaml.safe_dump(approved_doc, sort_keys=False), "utf-8")
        (self.odds / f"{odd_id}.approval.json").write_text(
            json.dumps(record, indent=2) + "\n", "utf-8")

    def approval_record(self, odd_id: str) -> dict[str, Any] | None:
        path = self.odds / f"{_check_id('odd_id', odd_id)}.approval.json"
        return json.loads(path.read_text("utf-8")) if path.is_file() else None

    def list_odds(self) -> list[dict[str, Any]]:
        """Stored ODDs, newest first: id, name, version, parameter count, approval."""
        out = []
        files = [p for p in self.odds.glob("*.yaml") if not p.name.endswith(".approved.yaml")]
        for path in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True):
            odd_id = path.stem
            if not ID_PATTERN.match(odd_id):
                continue
            doc = yaml.safe_load(path.read_text("utf-8")) or {}
            out.append({"odd_id": odd_id, "name": doc.get("name"), "version": doc.get("version"),
                        "parameters": len(doc.get("parameters") or []),
                        "ontology": doc.get("ontology"), "approved": self.is_approved(odd_id)})
        return out

    def list_specs(self) -> list[dict[str, Any]]:
        out = []
        for path in sorted(self.specs.glob("*.yaml"), key=lambda p: p.stat().st_mtime,
                           reverse=True):
            if not ID_PATTERN.match(path.stem):
                continue
            doc = yaml.safe_load(path.read_text("utf-8")) or {}
            out.append({"specs_id": path.stem, "name": doc.get("name"),
                        "version": doc.get("version"), "specs": len(doc.get("specs") or [])})
        return out

    def get_specs(self, specs_id: str) -> dict[str, Any]:
        return yaml.safe_load(self.specs_path(specs_id).read_text("utf-8"))

    # --- specs ----------------------------------------------------------------------

    def put_specs(self, doc: dict[str, Any]) -> str:
        specs_id = content_id(doc)
        path = self.specs / f"{specs_id}.yaml"
        if not path.exists():
            path.write_text(yaml.safe_dump(doc, sort_keys=False), "utf-8")
        return specs_id

    def specs_path(self, specs_id: str) -> Path:
        path = self.specs / f"{_check_id('specs_id', specs_id)}.yaml"
        if not path.is_file():
            raise WorkspaceError(f"no specs {specs_id}")
        return path

    # --- policies -------------------------------------------------------------------

    def policies(self) -> dict[str, PolicyEntry]:
        """The allowlist. Only these policies can be run; tool arguments never name code."""
        if not self.policies_file.is_file():
            return {}
        data = yaml.safe_load(self.policies_file.read_text("utf-8")) or {}
        out = {}
        base = self.policies_file.parent
        for name, entry in (data.get("policies") or {}).items():
            if not isinstance(entry, dict) or not isinstance(entry.get("factory"), str):
                raise WorkspaceError(f"{self.policies_file.name}: policy {name!r} needs a "
                                     "factory: 'path/to/file.py:attribute'")
            module, _, attr = entry["factory"].rpartition(":")
            if not module or not attr:
                raise WorkspaceError(f"policy {name!r}: factory must be 'file.py:attribute'")
            path = (base / module).resolve() if module.endswith(".py") else None
            factory = f"{path}:{attr}" if path else entry["factory"]
            out[name] = PolicyEntry(name=name, factory=factory,
                                    args=dict(entry.get("args") or {}),
                                    version=str(entry.get("version", "")),
                                    description=entry.get("description", ""))
        return out

    def policy(self, ref: str) -> PolicyEntry:
        policies = self.policies()
        if ref not in policies:
            known = ", ".join(sorted(policies)) or "none registered"
            raise WorkspaceError(f"policy {ref!r} is not in {self.policies_file.name} "
                                 f"(allowed: {known})")
        return policies[ref]


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
