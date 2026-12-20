# SPDX-License-Identifier: Apache-2.0
"""The Niyamic-ai MATLAB worker: runs scenario batches on a MATLAB VM for a remote Niyamic-ai.

Hosting option (b) runs the Niyamic-ai MCP server in Azure Container Apps and MATLAB on a separate
licensed VM. The MATLAB MCP server runs any MATLAB code it is given, so it is not put on the
network. This worker runs on the VM instead, next to MATLAB, and offers a much narrower
HTTPS API::

    GET  /health            liveness (no auth, no details)
    POST /v1/info           MATLAB release, toolboxes, worker version and template hashes
    POST /v1/model-tests    run a bundle's model tests
    POST /v1/batch          simulate a batch of scenarios; returns traces or errors

A request carries data only: the bundle's parameter file and scenario values. The worker never
accepts MATLAB code. It rebuilds each bundle from **its own** installed templates and refuses a
request whose template or parameter-file hashes differ from what it rebuilt. So the model that
ran is exactly the one the report records, and a compromised caller cannot run its own code.
Every field is checked (:func:`~niyamic_ai.backends.matlab_mcp.executor.check_params`,
:func:`~niyamic_ai.backends.matlab_mcp.executor.check_batch`). The worker starts the MATLAB MCP
server itself over stdio (``NIYAMIC_AI_MATLAB_MCP``) and runs one batch at a time.

Every ``/v1`` call needs a bearer token: the ``NIYAMIC_AI_WORKER_TOKEN`` secret, or an Entra ID
token with a required app role. On a non-loopback address the worker serves TLS only.

    niyamic-ai-matlab-worker --host 10.0.2.4 --port 8766 --tls-cert worker.crt --tls-key worker.key
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from niyamic_ai.backends.matlab_mcp.client import MatlabMCPError, server_command
from niyamic_ai.backends.matlab_mcp.executor import (
    BatchError,
    LocalExecutor,
    check_batch,
    check_params,
)
from niyamic_ai.envbuild import EnvironmentBundle, load_bundle
from niyamic_ai.envbuild.base import MANIFEST, PARAMS
from niyamic_ai.envbuild.matlab_ecm import MatlabECMBuilder
from niyamic_ai.ledger import sha256_file, sha256_of
from niyamic_ai.secrets import RedactingFilter, redact

log = logging.getLogger("niyamic_ai.worker")

MAX_BODY = 8 * 1024 * 1024
DEFAULT_PORT = 8766


def _sha_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


class Worker:
    """Validates requests, rebuilds bundles from local templates, runs one batch at a time."""

    def __init__(self, executor: LocalExecutor, envs_dir: str | Path):
        self.executor = executor
        self.envs_dir = Path(envs_dir)
        self.envs_dir.mkdir(parents=True, exist_ok=True)
        self.builder = MatlabECMBuilder()
        self.templates = {name: self.builder.template_dir().joinpath(name).read_bytes()
                          for name in self.builder.template_files()}
        self.template_hashes = {n: _sha_bytes(b) for n, b in self.templates.items()}
        self.lock = threading.Lock()
        self.info: dict[str, Any] = {}

    def start(self) -> None:
        self.info = self.executor.start()

    def close(self) -> None:
        self.executor.close()

    def describe(self) -> dict[str, Any]:
        from niyamic_ai import __version__

        return {**self.info, "worker": {"niyamic_ai_version": __version__,
                                        "builder": self.builder.name,
                                        "template_version": self.builder.template_version,
                                        "templates": self.template_hashes}}

    def materialize(self, payload: Any) -> EnvironmentBundle:
        """The bundle for ``payload``, rebuilt here from local templates and checked params."""
        expected = {"hash", "builder", "template_version", "files", "params"}
        if not isinstance(payload, dict) or set(payload) != expected:
            raise BatchError(f"bundle must have exactly {sorted(expected)}")
        if payload["builder"] != self.builder.name or \
                payload["template_version"] != self.builder.template_version:
            raise BatchError(f"this worker builds {self.builder.name} template version "
                             f"{self.builder.template_version}")
        files = payload["files"]
        if not isinstance(files, dict) or set(files) != {*self.templates, PARAMS}:
            raise BatchError("bundle files do not match this worker's templates")
        for name, digest in self.template_hashes.items():
            if files[name] != digest:
                raise BatchError(f"{name} differs from this worker's template (the caller and "
                                 "the worker run different Niyamic-ai versions)")
        params = check_params(payload["params"])
        params_bytes = (json.dumps(params, indent=2, sort_keys=True) + "\n").encode()
        if _sha_bytes(params_bytes) != files[PARAMS]:
            raise BatchError("params.json does not match its recorded hash")
        digest = sha256_of({"builder": self.builder.name,
                            "template_version": self.builder.template_version,
                            "files": files})[:24]
        target = self.envs_dir / digest
        if (target / MANIFEST).is_file():
            return load_bundle(target)
        tmp = Path(tempfile.mkdtemp(prefix=f".{digest}-", dir=self.envs_dir))
        try:
            for name, data in self.templates.items():
                (tmp / name).write_bytes(data)
            (tmp / PARAMS).write_bytes(params_bytes)
            manifest = {"bundle_hash": digest, "builder": self.builder.name,
                        "backend": self.builder.backend,
                        "template_version": self.builder.template_version,
                        "caller_bundle_hash": str(payload["hash"])[:64],
                        "files": {n: sha256_file(tmp / n) for n in [*self.templates, PARAMS]},
                        "tools": {}}
            (tmp / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
            try:
                tmp.rename(target)
            except OSError:  # built concurrently: use that one
                shutil.rmtree(tmp, ignore_errors=True)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        return load_bundle(target)

    def model_tests(self, body: Any) -> dict[str, Any]:
        bundle = self.materialize((body or {}).get("bundle"))
        with self.lock:
            return self.executor.model_tests(bundle)

    def batch(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict) or set(body) != {"bundle", "scenarios", "parallel"}:
            raise BatchError("a batch has exactly bundle, scenarios and parallel")
        if not isinstance(body["parallel"], bool):
            raise BatchError("parallel must be true or false")
        bundle = self.materialize(body["bundle"])
        scenarios = check_batch(body["scenarios"])
        with self.lock:
            results = self.executor.run_batch(bundle, scenarios, body["parallel"])
        return {"bundle": bundle.hash, "results": results}


def create_app(worker: Worker, verifier: Any) -> Any:
    """The worker's ASGI app (Starlette, installed with the ``[mcp]`` extra)."""
    import anyio
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def authorized(request: Request) -> Any:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return None
        return await verifier.verify_token(header[7:].strip())

    async def read_body(request: Request) -> Any:
        length = request.headers.get("content-length")
        if length is not None and int(length) > MAX_BODY:
            raise BatchError("request too large")
        data = await request.body()
        if len(data) > MAX_BODY:
            raise BatchError("request too large")
        return json.loads(data or b"{}")

    def endpoint(fn: Any, name: str) -> Any:
        async def handle(request: Request) -> JSONResponse:
            principal = await authorized(request)
            if principal is None:
                log.info("%s refused: no valid token", name)
                return JSONResponse({"error": "unauthorized"}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer"})
            try:
                body = await read_body(request)
                out = await anyio.to_thread.run_sync(fn, body)
            except (BatchError, ValueError) as exc:
                log.info("%s rejected: %s", name, redact(str(exc)))
                return JSONResponse({"error": redact(str(exc))}, status_code=400)
            except MatlabMCPError as exc:
                log.warning("%s failed: %s", name, redact(str(exc)))
                return JSONResponse({"error": redact(str(exc))}, status_code=502)
            log.info("%s by %s ok", name, getattr(principal, "client_id", "?"))
            return JSONResponse(out)
        return handle

    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    return Starlette(routes=[
        Route("/health", health, methods=["GET"]),
        Route("/v1/info", endpoint(lambda body: worker.describe(), "info"), methods=["POST"]),
        Route("/v1/model-tests", endpoint(worker.model_tests, "model-tests"), methods=["POST"]),
        Route("/v1/batch", endpoint(worker.batch, "batch"), methods=["POST"]),
    ])


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", default="127.0.0.1",
                   help="bind address: the VM's private IP (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--auth", choices=["token", "entra"], default="token",
                   help="bearer token from NIYAMIC_AI_WORKER_TOKEN, or Entra ID JWTs")
    p.add_argument("--entra-tenant")
    p.add_argument("--entra-audience", help="the worker app's Application ID URI or client id")
    p.add_argument("--entra-role", action="append", default=[],
                   help="app role the caller must hold (repeatable), e.g. Niyamic-ai.Worker")
    p.add_argument("--tls-cert", help="TLS certificate (PEM); required off loopback")
    p.add_argument("--tls-key", help="TLS private key (PEM)")
    p.add_argument("--envs-dir", default=".niyamic-ai/worker/envs",
                   help="where rebuilt bundles and batch files are kept")
    p.add_argument("--timeout", type=float, default=3600.0, help="limit for one MATLAB call (s)")
    p.add_argument("--log-level", default="INFO")


def serve(args: argparse.Namespace) -> int:
    import os

    from niyamic_ai.backends.matlab_mcp import DEFAULT_PASS_ENV, SERVER_ENV_PREFIX
    from niyamic_ai.mcp.auth import TOKEN_NAME, EntraTokenVerifier, StaticTokenVerifier
    from niyamic_ai.mcp.server import _is_loopback

    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(RedactingFilter())
    logging.basicConfig(level=args.log_level.upper(), handlers=[handler], force=True)
    if not _is_loopback(args.host) and not (args.tls_cert and args.tls_key):
        print("refusing to serve off loopback without --tls-cert and --tls-key", file=sys.stderr)
        return 2
    if args.auth == "entra":
        verifier: Any = EntraTokenVerifier(args.entra_tenant, args.entra_audience,
                                           required_roles=args.entra_role)
    else:
        from niyamic_ai.secrets import get_secret

        secret = get_secret("NIYAMIC_AI_WORKER_TOKEN", required=False)
        if secret is None:
            print(f"--auth token needs the NIYAMIC_AI_WORKER_TOKEN secret (like {TOKEN_NAME})",
                  file=sys.stderr)
            return 2
        verifier = StaticTokenVerifier(secret.reveal())
    env = {k: v for k, v in os.environ.items()
           if k in DEFAULT_PASS_ENV or k.startswith(SERVER_ENV_PREFIX)}
    envs = Path(args.envs_dir)
    executor = LocalExecutor(server_command(None), env=env, timeout_s=args.timeout,
                             work_dir=envs.parent / "work")
    worker = Worker(executor, envs)
    worker.start()
    log.info("MATLAB worker on %s:%d; MATLAB MCP tools: %s", args.host, args.port,
             ", ".join(worker.info.get("matlab_mcp_server", [])))
    try:
        import uvicorn

        uvicorn.run(create_app(worker, verifier), host=args.host, port=args.port,
                    ssl_certfile=args.tls_cert, ssl_keyfile=args.tls_key, log_level="warning",
                    limit_concurrency=8)
    finally:
        worker.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="niyamic-ai-matlab-worker",
                                description=__doc__.split("\n\n")[0])
    add_arguments(p)
    return serve(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
