# SPDX-License-Identifier: Apache-2.0
"""What the MCP tools do, independent of the transport (tested directly and through MCP).

Every tool takes data, never code or paths: ODDs and specs are documents, policies are names
from the ``policies.yaml`` allowlist, environments and reports are content hashes. The verdict
comes from the same :func:`niyamic_ai.runner.execute` as ``niyamic-ai run``; no model decides it.
"""
from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from typing import Any, Literal

import yaml

from niyamic_ai.ledger import IntegrityError, read_report, sha256_of, verify_report
from niyamic_ai.ledger.signing import SignatureError
from niyamic_ai.mcp import approval
from niyamic_ai.mcp.jobs import Job, JobRunner, JobStore
from niyamic_ai.mcp.models import EnvOptionsInput, RunConfigInput
from niyamic_ai.mcp.workspace import Workspace, WorkspaceError, now
from niyamic_ai.odd import load_odd
from niyamic_ai.odd.ontology import BUNDLED, load_ontology
from niyamic_ai.odd.validation import ODDValidationError, check_odd
from niyamic_ai.secrets import get_secret, redact

SIGNING_KEY_NAME = "NIYAMIC_AI_SIGNING_KEY"
MATLAB_COMMAND_ENV = "NIYAMIC_AI_MATLAB_MCP"
MATLAB_WORKER_ENV = "NIYAMIC_AI_MATLAB_WORKER"
REPORT_DIGEST_LEN = 64


class ToolError(ValueError):
    """A refused or failed tool call; its message is returned to the client."""


def _check_ontology_name(name: str | None) -> None:
    if name is not None and name not in BUNDLED:
        raise ToolError(f"ontology must be a bundled pack ({', '.join(BUNDLED)}); paths are "
                        "not accepted over MCP")


def _validated_odd(doc: dict[str, Any], *, strict: bool = False) -> tuple[list[str], list[str]]:
    if not isinstance(doc, dict):
        raise ToolError("odd must be an ODD document (an object)")
    _check_ontology_name(doc.get("ontology"))
    report = check_odd(doc, strict=strict)
    return report.errors, report.warnings


class NiyamicAiService:
    def __init__(self, workspace: Workspace, *, max_concurrent: int = 1,
                 matlab_command: list[str] | None = None, start_jobs: bool = True):
        self.ws = workspace
        self.jobs = JobStore(workspace.jobs / "jobs.sqlite")
        env_cmd = os.environ.get(MATLAB_COMMAND_ENV)
        self.matlab_command = matlab_command or (shlex.split(env_cmd) if env_cmd else None)
        # A remote MATLAB worker (hosting option b); used when no local command is set.
        self.matlab_worker = os.environ.get(MATLAB_WORKER_ENV) or None
        self.runner = JobRunner(self.jobs, self._handle, max_concurrent=max_concurrent)
        if start_jobs:
            self.runner.start()

    def close(self) -> None:
        self.runner.stop()

    # --- ontology and ODDs ------------------------------------------------------------

    def ontology_resolve(self, phrases: list[str], ontology: str = "core",
                         top_k: int = 5) -> dict[str, Any]:
        """Deterministic lookup of phrases in a bundled ontology (names, aliases, then
        hashed-text similarity). No model is called."""
        from niyamic_ai.odd.resolve import Candidate, ExactResolver
        from niyamic_ai.odd.shortlist import Shortlister

        _check_ontology_name(ontology)
        onto = load_ontology(ontology)
        short = Shortlister(onto, k=top_k)
        resolver = ExactResolver()
        resolver.bind(onto)
        out = []
        for phrase in phrases:
            cand = Candidate(name=phrase.strip().replace(" ", "_").lower(), phrase=phrase)
            options = short(cand.query(), exact_keys=[phrase])
            res = resolver.resolve(cand, options, phrase)
            out.append({
                "phrase": phrase,
                "match": res.entry.name if res.entry else None,
                "matched_by": "exact name or alias" if res.entry else None,
                "candidates": [{"entry": s.entry.name, "label": s.entry.label,
                                "score": s.score, "unit": s.entry.unit,
                                "grounding": s.entry.grounding} for s in options],
            })
        return {"ontology": onto.ref, "results": out,
                "note": "Candidates below an exact match are suggestions; a human decides."}

    def author_odd(self, description: str, ontology: str = "core",
                   resolver: Literal["exact", "llm"] = "exact") -> dict[str, Any]:
        """Draft an ODD with Claude (needs ANTHROPIC_API_KEY on the server). Not approved."""
        from niyamic_ai.odd.authoring import draft_odd

        _check_ontology_name(ontology)
        odd = draft_odd(description, ontology=ontology, resolver=resolver)
        doc = odd.to_dict()
        odd_id = self.ws.put_odd(doc)
        return {"odd_id": odd_id, "approved": False, "odd": doc,
                "warnings": check_odd(doc).warnings,
                "next": f"A human reviews the draft and runs `niyamic-ai approve {odd_id}`, then "
                        "passes the printed token to niyamic_ai_approve_odd."}

    def validate(self, odd: dict[str, Any] | None = None, specs: dict[str, Any] | None = None,
                 strict: bool = False) -> dict[str, Any]:
        """Validate an ODD and/or STL specs; store valid ones and return their ids."""
        if odd is None and specs is None:
            raise ToolError("give odd, specs or both")
        out: dict[str, Any] = {"valid": True}
        if odd is not None:
            errors, warnings = _validated_odd(odd, strict=strict)
            out["odd"] = {"errors": errors, "warnings": warnings}
            if errors:
                out["valid"] = False
            else:
                odd_id = self.ws.put_odd(odd)
                out["odd"].update(odd_id=odd_id, approved=self.ws.is_approved(odd_id))
        if specs is not None:
            errors = self._check_specs(specs)
            out["specs"] = {"errors": errors}
            if errors:
                out["valid"] = False
            else:
                out["specs"]["specs_id"] = self.ws.put_specs(specs)
        return out

    @staticmethod
    def _check_specs(doc: dict[str, Any]) -> list[str]:
        from niyamic_ai.metrics.stl import load_specs

        if not isinstance(doc, dict):
            return ["specs must be a document (an object)"]
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "specs.yaml"
            path.write_text(yaml.safe_dump(doc), "utf-8")
            try:
                load_specs(path)
            except Exception as exc:  # parse and schema errors alike are reported
                return [redact(str(exc))]
        return []

    def approve_odd(self, odd_id: str, approval_token: str) -> dict[str, Any]:
        """Approve a stored ODD with a token a human made with ``niyamic-ai approve``."""
        doc = self.ws.get_odd(odd_id)
        if not approval.check_token(odd_id, doc, approval_token):
            raise ToolError("approval token is not valid for this ODD (it approves one ODD's "
                            "exact content; ask the human to run `niyamic-ai approve` again)")
        when = now()
        approved = approval.approve_document(doc, "token holder", when)
        checked = check_odd(approved, strict=True)
        if checked.errors:
            raise ToolError("the approved ODD fails strict validation: "
                            + "; ".join(checked.errors))
        self.ws.approve_odd(odd_id, approved, {
            "odd_id": odd_id, "approved_at": when, "odd_sha256": sha256_of(doc),
            "approved_sha256": sha256_of(approved), "method": "hmac-token"})
        return {"odd_id": odd_id, "approved": True, "approved_at": when,
                "warnings": checked.warnings}

    def _approved_odd_path(self, odd_id: str) -> Path:
        if not self.ws.is_approved(odd_id):
            raise ToolError(f"ODD {odd_id} is not approved; a human must approve it first "
                            "(niyamic-ai approve, then niyamic_ai_approve_odd)")
        return self.ws.odd_path(odd_id, approved=True)

    # --- environments -----------------------------------------------------------------

    def build_environment(self, odd_id: str, backend: Literal["matlab_mcp"] = "matlab_mcp",
                          options: EnvOptionsInput | None = None) -> dict[str, Any]:
        from niyamic_ai.envbuild import EnvironmentError, build_for_odd

        odd = load_odd(self._approved_odd_path(odd_id))
        opts = (options or EnvOptionsInput()).model_dump()
        try:
            bundle = build_for_odd(odd, opts, self.ws.envs, base_dir=self.ws.root,
                                   backend=backend)
        except EnvironmentError as exc:
            raise ToolError(str(exc)) from exc
        m = bundle.manifest
        return {"env_hash": bundle.hash, "backend": m["backend"], "builder": m["builder"],
                "files": sorted(m["files"]), "resource": f"niyamic-ai://env/{bundle.hash}",
                "note": bundle.params.get("note", "")}

    def env_manifest(self, env_hash: str) -> dict[str, Any]:
        from niyamic_ai.envbuild import load_bundle

        if len(env_hash) != 24 or any(c not in "0123456789abcdef" for c in env_hash):
            raise ToolError("env hash must be 24 hex characters")
        path = self.ws.envs / env_hash
        if not path.is_dir():
            raise ToolError(f"no environment {env_hash}")
        return load_bundle(path).manifest

    # --- runs -------------------------------------------------------------------------

    def run(self, odd_id: str, specs_id: str, policy: str, config: RunConfigInput
            ) -> dict[str, Any]:
        """Queue an evaluation; returns at once with a job id."""
        self._approved_odd_path(odd_id)
        self.ws.specs_path(specs_id)
        entry = self.ws.policy(policy)
        if config.backend.type == "matlab_mcp":
            env_hash = config.backend.options.get("env_hash")
            if not env_hash:
                raise ToolError("matlab_mcp runs need options.env_hash from "
                                "niyamic_ai_build_environment")
            manifest = self.env_manifest(str(env_hash))
            built_for = manifest["odd"]["sha256"]
            if built_for != sha256_of(load_odd(self.ws.odd_path(odd_id, approved=True))
                                      .to_dict()):
                raise ToolError(f"environment {env_hash} was built for a different ODD")
            if not (self.matlab_command or self.matlab_worker):
                raise ToolError(f"the server has no MATLAB: set {MATLAB_COMMAND_ENV} (local) "
                                f"or {MATLAB_WORKER_ENV} (a MATLAB worker)")
        inputs = {"odd_id": odd_id, "specs_id": specs_id, "policy": entry.name,
                  "config": config.model_dump()}
        job = self.jobs.create("run", inputs, sha256_of(inputs), total=config.runs)
        self.runner.notify()
        return {"job_id": job.id, "state": job.state, "runs": config.runs,
                "poll": "niyamic_ai_job_status, then niyamic_ai_job_result when it has succeeded"}

    def _run_file(self, job: Job) -> Path:
        """The job's run config, written from allowlisted and validated inputs only."""
        inp = job.inputs
        cfg = inp["config"]
        entry = self.ws.policy(inp["policy"])
        backend: dict[str, Any] = {"type": cfg["backend"]["type"],
                                   "options": dict(cfg["backend"]["options"])}
        if backend["type"] == "matlab_mcp":
            backend["options"]["envs_dir"] = str(self.ws.envs)
            if self.matlab_command:
                backend["options"]["server_command"] = self.matlab_command
            else:  # the backend reads the worker URL, CA and token from the environment
                assert self.matlab_worker is not None
            backend["options"]["work_dir"] = str(self.ws.dir / "work")
        sampler = cfg["sampler"]
        run = {
            "name": f"mcp_{job.id}",
            "policy_name": entry.name,
            **({"policy_version": entry.version} if entry.version else {}),
            "odd": str(self.ws.odd_path(inp["odd_id"], approved=True)),
            "specs": str(self.ws.specs_path(inp["specs_id"])),
            "policy": {"factory": entry.factory, "args": entry.args},
            "backend": backend,
            "sampler": {"type": sampler["type"], "options": sampler["options"]},
            "runs": cfg["runs"],
            "seed": cfg["seed"],
            "verdict": cfg["verdict"],
            "keep_traces": "failures",
            "output": "report.json",
        }
        if cfg.get("batch_size"):
            run["batch_size"] = cfg["batch_size"]
        folder = self.ws.jobs / job.id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "run.yaml"
        path.write_text(yaml.safe_dump(run, sort_keys=False), "utf-8")
        return path

    def _handle(self, job: Job, progress: Any) -> dict[str, Any]:
        from niyamic_ai.config import load_run_config
        from niyamic_ai.runner import execute

        cfg = load_run_config(self._run_file(job))
        key = get_secret(SIGNING_KEY_NAME, required=False)
        sign = ("hmac-sha256", key.reveal()) if key is not None else None
        outcome = execute(cfg, sign=sign, progress=progress,
                          extra_inputs={"mcp_job": {"id": job.id, "odd_id": job.inputs["odd_id"],
                                                    "specs_id": job.inputs["specs_id"]}})
        digest = outcome.report["integrity"]["body_sha256"]
        return {"result": self._summary(outcome.report), "report_path": str(outcome.report_path),
                "report_digest": digest}

    @staticmethod
    def _summary(report: dict[str, Any]) -> dict[str, Any]:
        res = report["results"]
        return {
            "verdict": res["verdict"],
            "failure_probability": res["failure_probability"],
            "per_spec": {k: {"violations": v.get("failures"), "estimate": v.get("estimate"),
                             "upper": v.get("upper")} for k, v in res["per_spec"].items()},
            "coverage": {k: res["coverage"].get(k) for k in ("overall", "pairwise")
                         if k in res["coverage"]},
            "n_runs": res["n_runs"],
            "n_errors": res["n_errors"],
            "report_digest": report["integrity"]["body_sha256"],
            "signed": "signature" in report["integrity"],
        }

    def job_status(self, job_id: str) -> dict[str, Any]:
        return self._job(job_id).status()

    def job_result(self, job_id: str) -> dict[str, Any]:
        job = self._job(job_id)
        if job.state != "succeeded":
            raise ToolError(f"job {job_id} is {job.state}"
                            + (f": {job.error}" if job.error else "; poll niyamic_ai_job_status"))
        return {**(job.result or {}), "report": f"niyamic-ai://report/{job.report_digest}"}

    def _job(self, job_id: str) -> Job:
        if not isinstance(job_id, str) or len(job_id) != 16:
            raise ToolError("job_id must be a 16-character id")
        try:
            return self.jobs.get(job_id)
        except KeyError:
            raise ToolError(f"no job {job_id}") from None

    # --- reports ----------------------------------------------------------------------

    def report(self, digest: str) -> dict[str, Any]:
        if len(digest) != REPORT_DIGEST_LEN or any(c not in "0123456789abcdef" for c in digest):
            raise ToolError("report digest must be 64 hex characters")
        job = self.jobs.by_digest(digest)
        if job is None or not job.report_path:
            raise ToolError(f"no report {digest} on this server")
        return read_report(job.report_path)

    def test_report(self, digest: str, format: Literal["junit", "json"] = "junit"
                    ) -> dict[str, Any]:
        report = self.report(digest)
        if format == "json":
            return {"format": "json", "summary": self._summary(report)}
        from niyamic_ai.ledger.junit import to_junit

        return {"format": "junit", "xml": to_junit(report)}

    def verify_report(self, digest: str) -> dict[str, Any]:
        report = self.report(digest)
        key = get_secret(SIGNING_KEY_NAME, required=False)
        try:
            info = verify_report(report, key.reveal() if key is not None and
                                 "signature" in report["integrity"] else None)
        except (IntegrityError, SignatureError) as exc:
            return {"verified": False, "reason": str(exc)}
        return {"verified": True, **info, "verdict": report["results"]["verdict"]["status"]}

    @staticmethod
    def plan(max_failure_prob: float, confidence: float = 0.95) -> dict[str, Any]:
        from niyamic_ai.verdict import required_runs

        n = required_runs(max_failure_prob, confidence)
        return {"runs": n, "explanation": f"{n} failure-free runs show failure probability <= "
                f"{max_failure_prob:g} with {confidence:.0%} confidence; any failure needs more."}

    def policies(self) -> dict[str, Any]:
        return {name: {"version": p.version, "description": p.description}
                for name, p in self.ws.policies().items()}

    def odd_document(self, odd_id: str) -> dict[str, Any]:
        approved = self.ws.is_approved(odd_id)
        return {"odd_id": odd_id, "approved": approved,
                "odd": self.ws.get_odd(odd_id, approved=approved),
                "approval": self.ws.approval_record(odd_id)}


def dumps(value: Any) -> str:
    return json.dumps(value, indent=2, default=str)


__all__ = ["ODDValidationError", "ToolError", "NiyamicAiService", "WorkspaceError", "dumps"]
