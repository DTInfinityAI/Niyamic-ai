# SPDX-License-Identifier: Apache-2.0
"""The Niyamic-ai MCP server: ``niyamic-ai-mcp`` or ``niyamic-ai mcp serve``.

Tools (state-changing ones carry ``readOnlyHint: false`` and ``niyamic_ai/requires_approval`` in
their metadata, so clients such as Microsoft Foundry can require a human's approval):

============================ ====== ================================================================
tool                         writes what it does
============================ ====== ================================================================
niyamic_ai_ontology_resolve  no     look phrases up in a bundled ontology (deterministic)
niyamic_ai_author_odd        yes    draft an ODD with Claude; stored unapproved
niyamic_ai_validate          yes    validate an ODD and/or specs; store them, return ids
niyamic_ai_approve_odd       yes    approve an ODD with a human's token (``niyamic-ai approve``)
niyamic_ai_build_environment yes    generate the model bundle for an approved ODD
niyamic_ai_run               yes    queue an evaluation job (returns at once)
niyamic_ai_job_status        no     a job's state and progress
niyamic_ai_job_result        no     a finished job's verdict summary
niyamic_ai_test_report       no     JUnit XML or a JSON summary of a report
niyamic_ai_verify_report     no     check a report's digest and signature
niyamic_ai_plan              no     runs needed to show a failure-probability target
============================ ====== ================================================================

Resources: ``niyamic-ai://ontology/{pack}``, ``niyamic-ai://odd/{odd_id}``, ``niyamic-ai://env/{env_hash}``,
``niyamic-ai://report/{digest}`` and ``niyamic-ai://policies``. Prompt: ``evaluate_policy``.

Unknown tool arguments are rejected. Tool calls are logged with arguments passed through the
secrets redactor, and approval tokens are never logged.
"""
from __future__ import annotations

import argparse
import functools
import ipaddress
import json
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from niyamic_ai.mcp.models import EnvOptionsInput, RunConfigInput
from niyamic_ai.mcp.service import NiyamicAiService, ToolError, dumps
from niyamic_ai.mcp.workspace import Workspace, WorkspaceError
from niyamic_ai.secrets import RedactingFilter, redact

log = logging.getLogger("niyamic_ai.mcp")

APPROVAL_META = "niyamic_ai/requires_approval"
SENSITIVE_ARGS = {"approval_token"}
INSTRUCTIONS = """\
Niyamic-ai tests a robot or control policy against safety requirements and returns a statistical
verdict (PASS, FAIL or INCONCLUSIVE) with a signed evidence report. The verdict is computed
deterministically from simulation traces; never state a verdict the tools did not return.

Workflow: draft or validate an ODD (operating domain) -> a human approves it out of band and
gives you a token -> niyamic_ai_approve_odd -> niyamic_ai_validate the specs
-> niyamic_ai_build_environment (MATLAB models) -> niyamic_ai_run with a policy name from
niyamic-ai://policies -> poll niyamic_ai_job_status -> niyamic_ai_job_result
-> niyamic_ai_test_report / niyamic_ai_verify_report. Cite the report digest."""


def _log_call(name: str, kwargs: dict[str, Any]) -> None:
    shown = {k: ("[REDACTED]" if k in SENSITIVE_ARGS else v) for k, v in kwargs.items()}
    text = json.dumps(shown, default=lambda o: getattr(o, "model_dump", lambda: str(o))())
    log.info("tool %s %s", name, redact(text[:2000]))


def _wrap(name: str, fn: Callable[..., Any], error: type[Exception]) -> Callable[..., Any]:
    """Log the call (redacted) and turn failures into the SDK's ``error``, whose message the
    client sees. Messages are redacted too."""

    @functools.wraps(fn)
    def inner(**kwargs: Any) -> Any:
        _log_call(name, kwargs)
        try:
            return fn(**kwargs)
        except (ToolError, WorkspaceError, ValueError) as exc:
            log.info("tool %s refused: %s", name, redact(str(exc)))
            raise error(redact(str(exc))) from None
        except Exception as exc:
            log.warning("tool %s failed: %s: %s", name, type(exc).__name__, redact(str(exc)))
            raise error(redact(f"{type(exc).__name__}: {exc}")) from None
    return inner


def build_server(service: NiyamicAiService, *, token_verifier: Any = None, auth: Any = None) -> Any:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError as SDKToolError
    from mcp_types import ToolAnnotations

    from niyamic_ai import __version__

    server = MCPServer("niyamic_ai", instructions=INSTRUCTIONS, version=__version__,
                       token_verifier=token_verifier, auth=auth)

    def tool(name: str, fn: Callable[..., Any], description: str, *, writes: bool,
             idempotent: bool = True) -> None:
        annotations = ToolAnnotations(readOnlyHint=not writes, destructiveHint=False,
                                      idempotentHint=idempotent, openWorldHint=False)
        meta = {APPROVAL_META: writes}
        server.tool(name=name, description=description, annotations=annotations,
                    meta=meta)(_wrap(name, fn, SDKToolError))

    s = service

    def niyamic_ai_ontology_resolve(phrases: list[str],
                                    ontology: Literal["core", "battery"] = "core",
                               top_k: int = 5) -> dict[str, Any]:
        if not phrases or len(phrases) > 50:
            raise ToolError("give 1 to 50 phrases")
        return s.ontology_resolve(phrases, ontology, max(1, min(top_k, 20)))

    def niyamic_ai_author_odd(description: str, ontology: Literal["core", "battery"] = "core",
                         resolver: Literal["exact", "llm"] = "exact") -> dict[str, Any]:
        if len(description) > 20000:
            raise ToolError("description is longer than 20000 characters")
        return s.author_odd(description, ontology, resolver)

    def niyamic_ai_validate(odd: dict[str, Any] | None = None, specs: dict[str, Any] | None = None,
                       strict: bool = False) -> dict[str, Any]:
        return s.validate(odd, specs, strict)

    def niyamic_ai_approve_odd(odd_id: str, approval_token: str) -> dict[str, Any]:
        return s.approve_odd(odd_id, approval_token)

    def niyamic_ai_build_environment(odd_id: str, backend: Literal["matlab_mcp"] = "matlab_mcp",
                                options: EnvOptionsInput | None = None) -> dict[str, Any]:
        return s.build_environment(odd_id, backend, options)

    def niyamic_ai_run(odd_id: str, specs_id: str, policy: str, config: RunConfigInput
                  ) -> dict[str, Any]:
        return s.run(odd_id, specs_id, policy, config)

    def niyamic_ai_job_status(job_id: str) -> dict[str, Any]:
        return s.job_status(job_id)

    def niyamic_ai_job_result(job_id: str) -> dict[str, Any]:
        return s.job_result(job_id)

    def niyamic_ai_test_report(report_digest: str, format: Literal["junit", "json"] = "junit"
                          ) -> dict[str, Any]:
        return s.test_report(report_digest, format)

    def niyamic_ai_verify_report(report_digest: str) -> dict[str, Any]:
        return s.verify_report(report_digest)

    def niyamic_ai_plan(max_failure_prob: float, confidence: float = 0.95) -> dict[str, Any]:
        if not (0 < max_failure_prob < 1 and 0.5 < confidence < 1):
            raise ToolError("need 0 < max_failure_prob < 1 and 0.5 < confidence < 1")
        return s.plan(max_failure_prob, confidence)

    tool("niyamic_ai_ontology_resolve", niyamic_ai_ontology_resolve,
         "Look phrases up in a bundled parameter ontology (names and aliases first, then "
         "text similarity). Deterministic; returns candidates for a human to confirm.",
         writes=False)
    tool("niyamic_ai_author_odd", niyamic_ai_author_odd,
         "Draft an ODD (operating domain) from a plain-language description with Claude, "
         "resolving parameters against a bundled ontology. The draft is stored unapproved.",
         writes=True, idempotent=False)
    tool("niyamic_ai_validate", niyamic_ai_validate,
         "Validate an ODD document and/or an STL specs document. Valid documents are stored "
         "and their ids (odd_id, specs_id) returned.", writes=True)
    tool("niyamic_ai_approve_odd", niyamic_ai_approve_odd,
         "Approve a stored ODD with the approval token a human produced with "
         "`niyamic-ai approve ODD_ID`. Agents cannot create tokens.", writes=True)
    tool("niyamic_ai_build_environment", niyamic_ai_build_environment,
         "Generate the simulation environment bundle (MATLAB model from templates plus a "
         "parameter file) for an approved ODD. Returns its env_hash.", writes=True)
    tool("niyamic_ai_run", niyamic_ai_run,
         "Queue an evaluation of a registered policy on an approved ODD and validated specs. "
         "Returns a job_id at once; poll niyamic_ai_job_status.", writes=True, idempotent=False)
    tool("niyamic_ai_job_status", niyamic_ai_job_status, "State and progress of an evaluation job.",
         writes=False)
    tool("niyamic_ai_job_result", niyamic_ai_job_result,
         "Verdict, failure-probability bounds, per-spec results and report digest of a "
         "finished job.", writes=False)
    tool("niyamic_ai_test_report", niyamic_ai_test_report,
         "A report as JUnit XML (one test case per spec) or a JSON summary.", writes=False)
    tool("niyamic_ai_verify_report", niyamic_ai_verify_report,
         "Check a report's digest and, if signed, its signature.", writes=False)
    tool("niyamic_ai_plan", niyamic_ai_plan,
         "How many failure-free runs show a failure probability target at a confidence.",
         writes=False)

    @server.resource("niyamic-ai://ontology/{pack}", mime_type="application/yaml",
                     description="A bundled parameter ontology (core or battery).")
    def ontology_resource(pack: str) -> str:
        from niyamic_ai.odd.ontology import BUNDLED, load_ontology

        if pack not in BUNDLED:
            raise ToolError(f"unknown ontology {pack!r} (bundled: {', '.join(BUNDLED)})")
        import yaml

        return yaml.safe_dump(load_ontology(pack).to_dict(), sort_keys=False)

    @server.resource("niyamic-ai://odd/{odd_id}", mime_type="application/json",
                     description="A stored ODD, approved version if there is one.")
    def odd_resource(odd_id: str) -> str:
        return dumps(s.odd_document(odd_id))

    @server.resource("niyamic-ai://env/{env_hash}", mime_type="application/json",
                     description="An environment bundle's manifest.")
    def env_resource(env_hash: str) -> str:
        return dumps(s.env_manifest(env_hash))

    @server.resource("niyamic-ai://report/{digest}", mime_type="application/json",
                     description="A full evidence report by digest.")
    def report_resource(digest: str) -> str:
        return dumps(s.report(digest))

    @server.resource("niyamic-ai://policies", mime_type="application/json",
                     description="Policies registered in policies.yaml (the only ones runnable).")
    def policies_resource() -> str:
        return dumps(s.policies())

    @server.prompt(name="evaluate_policy",
                   description="Walk through evaluating a policy against requirements.")
    def evaluate_policy(policy: str, requirements: str, max_failure_prob: str = "0.05") -> str:
        return (
            f"Evaluate the policy '{policy}' against these requirements:\n{requirements}\n\n"
            "Steps:\n"
            "1. Read niyamic-ai://policies and check the policy is registered.\n"
            "2. Draft the operating domain with niyamic_ai_author_odd (or write it and call "
            "niyamic_ai_validate). Show the parameters to the user and ask them to approve it with "
            "`niyamic-ai approve ODD_ID`; wait for the token, then call niyamic_ai_approve_odd.\n"
            "3. Write STL specs for the requirements and call niyamic_ai_validate with them.\n"
            f"4. Call niyamic_ai_plan with max_failure_prob={max_failure_prob} to size the run.\n"
            "5. For a MATLAB model, call niyamic_ai_build_environment, "
            "then niyamic_ai_run with the "
            "env_hash; otherwise niyamic_ai_run directly.\n"
            "6. Poll niyamic_ai_job_status until it succeeds, then niyamic_ai_job_result.\n"
            "7. Report the verdict exactly as returned, with its bounds and the report digest. "
            "Do not reinterpret a FAIL or INCONCLUSIVE as a pass.")

    forbid_extra_arguments(server)
    return server


def forbid_extra_arguments(server: Any) -> None:
    """Reject unknown tool arguments (the SDK ignores them by default)."""
    for t in server._tool_manager.list_tools():
        t.parameters["additionalProperties"] = False
        t.fn_metadata.arg_model.model_config["extra"] = "forbid"
        t.fn_metadata.arg_model.model_rebuild(force=True)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def serve(args: argparse.Namespace) -> int:
    handler = logging.StreamHandler(sys.stderr)  # stdout carries the stdio protocol
    handler.addFilter(RedactingFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=args.log_level.upper(), handlers=[handler], force=True)
    for h in logging.getLogger().handlers:
        h.addFilter(RedactingFilter())

    ws = Workspace(Path(args.root), policies_file=args.policies)
    token_verifier = auth_settings = None
    if args.transport == "http":
        mode = args.auth or "token"
        if mode == "none" and not _is_loopback(args.host):
            print("refusing to serve without auth on a non-loopback address", file=sys.stderr)
            return 2
        url = args.public_url or f"http://{args.host}:{args.port}/mcp"
        if mode != "none":
            from mcp.server.auth.settings import AuthSettings

            from niyamic_ai.mcp.auth import EntraTokenVerifier, StaticTokenVerifier

            if mode == "token":
                token_verifier = StaticTokenVerifier()
                issuer = url
            else:
                token_verifier = EntraTokenVerifier(
                    args.entra_tenant, args.entra_audience, required_roles=args.entra_role,
                    required_scopes=args.entra_scope)
                issuer = token_verifier.issuer
            auth_settings = AuthSettings(issuer_url=issuer, resource_server_url=url)
    service = NiyamicAiService(ws, max_concurrent=args.max_concurrent)
    server = build_server(service, token_verifier=token_verifier, auth=auth_settings)
    log.info("niyamic_ai MCP server on %s (workspace %s, %d polic%s registered)", args.transport,
             ws.root, len(ws.policies()), "y" if len(ws.policies()) == 1 else "ies")
    try:
        if args.transport == "stdio":
            server.run("stdio")
        else:
            kwargs: dict[str, Any] = {"host": args.host, "port": args.port}
            if args.allowed_host:
                from mcp.server.transport_security import TransportSecuritySettings

                kwargs["transport_security"] = TransportSecuritySettings(
                    enable_dns_rebinding_protection=True,
                    allowed_hosts=args.allowed_host,
                    allowed_origins=[f"https://{h}" for h in args.allowed_host])
            server.run("streamable-http", **kwargs)
    finally:
        service.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    from niyamic_ai.mcp.options import make_parser

    return serve(make_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
