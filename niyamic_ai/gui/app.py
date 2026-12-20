# SPDX-License-Identifier: Apache-2.0
"""The Niyamic-ai web GUI: upload ODDs, specs and reports; run registered policies; view reports.

``niyamic-ai gui`` serves a single-page app (``niyamic_ai/gui/static``) and a JSON API from one
process. The API is a thin layer over :class:`niyamic_ai.mcp.service.NiyamicAiService`, so the GUI
follows exactly the rules agents follow over MCP:

- runs use only policies registered in ``policies.yaml``;
- an ODD is approved only with a token from ``niyamic-ai approve``;
- verdicts come only from the signed reports.

Uploaded reports are accepted only if their digest checks out. Every report is re-verified
each time it is viewed.

Security:
- **Binding.** The server binds to 127.0.0.1 by default. It refuses to listen on any other
  address without a ``NIYAMIC_AI_GUI_TOKEN`` bearer token.
- **Requests.** The Host header is checked against the allowed hosts. Uploads are size-limited
  and parsed as data only (YAML safe_load, JSON).
- **Rendering.** The page loads no third-party scripts; a strict Content-Security-Policy
  allows only its own files. The front end renders text with ``textContent``, never as
  HTML.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import yaml

from niyamic_ai.ledger import IntegrityError, verify_report
from niyamic_ai.ledger.signing import SignatureError
from niyamic_ai.mcp.models import EnvOptionsInput, RunConfigInput
from niyamic_ai.mcp.service import SIGNING_KEY_NAME, NiyamicAiService, ToolError
from niyamic_ai.mcp.workspace import Workspace, WorkspaceError
from niyamic_ai.secrets import get_secret, redact

log = logging.getLogger("niyamic_ai.gui")

STATIC = Path(__file__).parent / "static"
TOKEN_NAME = "NIYAMIC_AI_GUI_TOKEN"
MAX_DOCUMENT = 2 * 1024 * 1024    # ODD, specs, cell constants
MAX_REPORT = 64 * 1024 * 1024     # reports carry every run
DIGEST_CHARS = set("0123456789abcdef")

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; "
        "frame-ancestors 'none'; "
        "form-action 'self'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _digest(value: str) -> str:
    if len(value) != 64 or not set(value) <= DIGEST_CHARS:
        raise ApiError(400, "report digest must be 64 hex characters")
    return value


def _parse_document(data: bytes, name: str) -> dict[str, Any]:
    """YAML or JSON, parsed as data only."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError(400, f"{name} is not UTF-8 text") from None
    try:
        doc = json.loads(text) if name.lower().endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError) as exc:
        raise ApiError(400, f"{name} is not valid YAML/JSON: {redact(str(exc))[:300]}") from None
    if not isinstance(doc, dict):
        raise ApiError(400, f"{name} must contain a mapping at the top level")
    return doc


def _kind_of(doc: dict[str, Any]) -> str:
    if "integrity" in doc and "results" in doc:
        return "report"
    if "parameters" in doc:
        return "odd"
    if "specs" in doc:
        return "specs"
    raise ApiError(400, "could not tell whether this file is an ODD, specs or a report")


class Gui:
    """Request handlers; kept apart from Starlette so they are easy to test."""

    def __init__(self, service: NiyamicAiService):
        self.service = service
        self.ws: Workspace = service.ws
        self.reports_dir = self.ws.dir / "gui" / "reports"
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        from niyamic_ai.gui.docs import Library

        self.library = Library(self.ws.dir / "docs")
        self._preview_key = secrets.token_bytes(32)  # per process: links die on restart

    # --- documents --------------------------------------------------------------------

    def preview_link(self, path: str, ttl_s: int = 300) -> dict[str, Any]:
        """A short-lived link that shows one document in the page (no bearer token needed,
        so an iframe or img can load it; the token never goes into a URL)."""
        row, _ = self.library.get(path)
        if not row["preview"]:
            raise ApiError(400, f"{row['name']} cannot be previewed; download it instead")
        expires = int(time.time()) + ttl_s
        sig = hmac.new(self._preview_key, f"{row['path']}\n{expires}".encode(),
                       hashlib.sha256).hexdigest()
        query = urlencode({"path": row["path"], "exp": expires, "sig": sig})
        return {"url": f"/preview?{query}", "kind": row["preview"], "expires": expires}

    def check_preview(self, path: str, expires: str, sig: str) -> tuple[dict[str, Any], Any]:
        try:
            exp = int(expires)
        except ValueError:
            raise ApiError(403, "bad preview link") from None
        good = hmac.new(self._preview_key, f"{path}\n{exp}".encode(),
                        hashlib.sha256).hexdigest()
        if exp < time.time() or not hmac.compare_digest(good, sig or ""):
            raise ApiError(403, "preview link expired or invalid; open the document again")
        return self.library.get(path)

    # --- uploads ----------------------------------------------------------------------

    def upload(self, filename: str, data: bytes, kind: str = "auto") -> dict[str, Any]:
        if kind == "report" or (kind == "auto" and filename.lower().endswith(".json")
                                and len(data) > MAX_DOCUMENT):
            return self._upload_report(filename, data)
        if len(data) > MAX_DOCUMENT:
            raise ApiError(413, f"{filename} is larger than {MAX_DOCUMENT // 1024} KB")
        doc = _parse_document(data, filename)
        kind = _kind_of(doc) if kind == "auto" else kind
        if kind == "report":
            return self._store_report(doc, filename)
        if kind == "odd":
            out = self.service.validate(odd=doc)["odd"]
            return {"kind": "odd", "file": filename, **out}
        if kind == "specs":
            out = self.service.validate(specs=doc)["specs"]
            return {"kind": "specs", "file": filename, **out}
        raise ApiError(400, "kind must be auto, odd, specs or report")

    def _upload_report(self, filename: str, data: bytes) -> dict[str, Any]:
        if len(data) > MAX_REPORT:
            raise ApiError(413, f"{filename} is larger than {MAX_REPORT // 2**20} MB")
        try:
            report = json.loads(data)
        except ValueError:
            raise ApiError(400, f"{filename} is not JSON") from None
        if not isinstance(report, dict):
            raise ApiError(400, f"{filename} is not a report")
        return self._store_report(report, filename)

    def _store_report(self, report: dict[str, Any], filename: str) -> dict[str, Any]:
        check = self.verify(report)
        if not check["digest_ok"]:
            raise ApiError(422, f"{filename} was rejected: {check['reason']}")
        digest = check["digest"]
        path = self.reports_dir / f"{digest}.json"
        if not path.exists():
            path.write_text(json.dumps(report), "utf-8")
        return {"kind": "report", "file": filename, "report_digest": digest,
                "verification": check}

    # --- reports ----------------------------------------------------------------------

    @staticmethod
    def verify(report: dict[str, Any]) -> dict[str, Any]:
        """Digest always; signature when the report is signed and the key is available."""
        signed = "signature" in (report.get("integrity") or {})
        key = get_secret(SIGNING_KEY_NAME, required=False) if signed else None
        try:
            info = verify_report(report)
        except (IntegrityError, SignatureError, KeyError, TypeError) as exc:
            return {"digest_ok": False, "signature": "not checked",
                    "reason": str(exc) or "malformed report"}
        out = {"digest_ok": True, "digest": info["digest"], "signed": signed}
        if not signed:
            out["signature"] = "unsigned"
        elif key is None:
            out["signature"] = "not checked (no NIYAMIC_AI_SIGNING_KEY on this server)"
        else:
            try:
                verify_report(report, key.reveal())
                out["signature"] = "valid"
            except (IntegrityError, SignatureError) as exc:
                out["signature"] = f"INVALID: {exc}"
        return out

    def list_reports(self) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for job in self.service.jobs.list(500):
            if job.state == "succeeded" and job.report_digest and job.result:
                seen[job.report_digest] = self._row(job.result, job.report_digest,
                                                    source="run", job_id=job.id,
                                                    when=job.finished)
        for path in sorted(self.reports_dir.glob("*.json"), key=lambda p: p.stat().st_mtime,
                           reverse=True):
            digest = path.stem
            if digest in seen or len(digest) != 64:
                continue
            try:
                report = json.loads(path.read_text("utf-8"))
                summary = self.service._summary(report)
            except (ValueError, KeyError, TypeError):
                continue
            seen[digest] = self._row(summary, digest, source="upload", when=path.stat().st_mtime,
                                     report=report)
        return sorted(seen.values(), key=lambda r: r.get("when") or 0, reverse=True)

    def _row(self, summary: dict[str, Any], digest: str, *, source: str, when: Any,
             job_id: str | None = None, report: dict[str, Any] | None = None) -> dict[str, Any]:
        if report is None:
            report = self._load(digest)
        inputs = report.get("inputs", {}) if report else {}
        odd = inputs.get("odd") or {}
        return {"report_digest": digest, "source": source, "job_id": job_id, "when": when,
                "verdict": summary["verdict"]["status"],
                "failure_upper": summary["failure_probability"].get("upper"),
                "n_runs": summary.get("n_runs"), "signed": summary.get("signed"),
                "policy": inputs.get("policy_name") or inputs.get("policy"),
                "policy_version": inputs.get("policy_version"),
                "odd": f"{odd.get('name')} {odd.get('version')}" if odd else None,
                "created_at": report.get("created_at") if report else None}

    def _load(self, digest: str) -> dict[str, Any] | None:
        path = self.reports_dir / f"{digest}.json"
        if path.is_file():
            return json.loads(path.read_text("utf-8"))
        job = self.service.jobs.by_digest(digest)
        if job is not None and job.report_path and Path(job.report_path).is_file():
            return json.loads(Path(job.report_path).read_text("utf-8"))
        return None

    def report(self, digest: str) -> dict[str, Any]:
        report = self._load(_digest(digest))
        if report is None:
            raise ApiError(404, f"no report {digest}")
        return {"report": report, "verification": self.verify(report),
                "summary": self.service._summary(report)}

    def report_download(self, digest: str, fmt: str) -> tuple[str, str, str]:
        report = self._load(_digest(digest))
        if report is None:
            raise ApiError(404, f"no report {digest}")
        if fmt == "junit":
            from niyamic_ai.ledger.junit import to_junit

            return to_junit(report), "application/xml", f"niyamic_ai-{digest[:12]}.junit.xml"
        if fmt == "json":
            return (json.dumps(report, indent=2), "application/json",
                    f"niyamic_ai-{digest[:12]}.report.json")
        raise ApiError(400, "format must be json or junit")

    # --- domains, runs, jobs ----------------------------------------------------------

    def odd(self, odd_id: str) -> dict[str, Any]:
        from niyamic_ai.odd.validation import check_odd

        doc = self.service.odd_document(odd_id)
        check = check_odd(doc["odd"])
        return {**doc, "errors": check.errors, "warnings": check.warnings}

    def specs(self, specs_id: str) -> dict[str, Any]:
        return {"specs_id": specs_id, "specs": self.ws.get_specs(specs_id)}

    def approve(self, odd_id: str, body: dict[str, Any]) -> dict[str, Any]:
        token = body.get("approval_token")
        if not isinstance(token, str) or len(token) > 200:
            raise ApiError(400, "approval_token is required")
        return self.service.approve_odd(odd_id, token.strip())

    def build_environment(self, odd_id: str, model: str, cell_name: str, cell_data: bytes,
                          dt_s: float, horizon_s: float) -> dict[str, Any]:
        if len(cell_data) > MAX_DOCUMENT:
            raise ApiError(413, "cell constants file is too large")
        cell = _parse_document(cell_data, cell_name)
        cell = cell.get("cell", cell)
        options = EnvOptionsInput.model_validate(
            {"model": model, "cell": cell, "dt_s": dt_s, "horizon_s": horizon_s})
        return self.service.build_environment(odd_id, options=options)

    def run(self, body: dict[str, Any]) -> dict[str, Any]:
        for key in ("odd_id", "specs_id", "policy", "config"):
            if key not in body:
                raise ApiError(400, f"{key} is required")
        extra = sorted(set(body) - {"odd_id", "specs_id", "policy", "config"})
        if extra:
            raise ApiError(400, f"unknown fields {extra}")
        config = RunConfigInput.model_validate(body["config"])
        return self.service.run(str(body["odd_id"]), str(body["specs_id"]),
                                str(body["policy"]), config)

    def jobs(self) -> list[dict[str, Any]]:
        out = []
        for job in self.service.jobs.list(200):
            row = job.status()
            row.update(policy=job.inputs.get("policy"), odd_id=job.inputs.get("odd_id"),
                       specs_id=job.inputs.get("specs_id"),
                       backend=(job.inputs.get("config") or {}).get("backend", {}).get("type"),
                       verdict=(job.result or {}).get("verdict", {}).get("status"))
            out.append(row)
        return out

    def info(self) -> dict[str, Any]:
        from niyamic_ai import __version__

        return {
            "version": __version__,
            "workspace": str(self.ws.root),
            "policies": self.service.policies(),
            "approval_key": get_secret("NIYAMIC_AI_APPROVAL_KEY", required=False) is not None,
            "signing_key": get_secret(SIGNING_KEY_NAME, required=False) is not None,
            "matlab": bool(self.service.matlab_command or self.service.matlab_worker),
            "counts": {"odds": len(self.ws.list_odds()), "specs": len(self.ws.list_specs()),
                       "jobs_running": self.service.jobs.count("queued", "running")},
        }


def create_app(service: NiyamicAiService, *, token: str | None = None,
               allowed_hosts: list[str] | None = None) -> Any:
    """The ASGI app. ``token``: require ``Authorization: Bearer <token>`` on the API."""
    import anyio
    from starlette.applications import Starlette
    from starlette.middleware import Middleware
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.requests import Request
    from starlette.responses import FileResponse, JSONResponse, Response
    from starlette.routing import Mount, Route
    from starlette.staticfiles import StaticFiles

    gui = Gui(service)
    expected = token.encode() if token else None

    def authorized(request: Request) -> bool:
        if expected is None:
            return True
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return False
        return hmac.compare_digest(header[7:].strip().encode(), expected)

    def api(fn: Any) -> Any:
        async def handle(request: Request) -> Response:
            if not authorized(request):
                return JSONResponse({"error": "unauthorized"}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer", **SECURITY_HEADERS})
            try:
                result = await fn(request)
            except ApiError as exc:
                return JSONResponse({"error": exc.message}, status_code=exc.status,
                                    headers=SECURITY_HEADERS)
            except (ToolError, WorkspaceError, ValueError) as exc:
                return JSONResponse({"error": redact(str(exc))[:2000]}, status_code=400,
                                    headers=SECURITY_HEADERS)
            except Exception as exc:  # never leak a traceback to the browser
                log.exception("GUI request failed")
                return JSONResponse({"error": redact(f"{type(exc).__name__}: {exc}")[:500]},
                                    status_code=500, headers=SECURITY_HEADERS)
            if isinstance(result, Response):
                for k, v in SECURITY_HEADERS.items():  # keep a route's own stricter headers
                    if k not in result.headers:
                        result.headers[k] = v
                return result
            return JSONResponse(result, headers=SECURITY_HEADERS)
        return handle

    async def sync(fn: Any, *args: Any) -> Any:
        return await anyio.to_thread.run_sync(fn, *args)

    async def body_json(request: Request) -> dict[str, Any]:
        data = await request.body()
        if len(data) > MAX_DOCUMENT:
            raise ApiError(413, "request too large")
        try:
            body = json.loads(data or b"{}")
        except ValueError:
            raise ApiError(400, "request body must be JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "request body must be a JSON object")
        return body

    async def form(request: Request, limit: int) -> Any:
        length = int(request.headers.get("content-length") or 0)
        if length > limit + 65536:
            raise ApiError(413, "upload too large")
        return await request.form(max_files=1, max_fields=8, max_part_size=limit)

    async def upload(request: Request) -> Any:
        data = await form(request, MAX_REPORT)
        item = data.get("file")
        if item is None or not hasattr(item, "read"):
            raise ApiError(400, "attach a file in the 'file' field")
        content = await item.read()
        kind = str(data.get("kind") or "auto")
        name = Path(item.filename or "upload").name[:200]
        return await sync(gui.upload, name, content, kind)

    async def environments(request: Request) -> Any:
        data = await form(request, MAX_DOCUMENT)
        item = data.get("cell")
        if item is None or not hasattr(item, "read"):
            raise ApiError(400, "attach the cell constants file in the 'cell' field")
        content = await item.read()
        try:
            dt_s = float(data.get("dt_s") or 10.0)
            horizon_s = float(data.get("horizon_s") or 7200.0)
        except ValueError:
            raise ApiError(400, "dt_s and horizon_s must be numbers") from None
        return await sync(gui.build_environment, str(data.get("odd_id") or ""),
                          str(data.get("model") or "auto"), Path(item.filename or "cell").name,
                          content, dt_s, horizon_s)

    async def run(request: Request) -> Any:
        return await sync(gui.run, await body_json(request))

    async def approve(request: Request) -> Any:
        return await sync(gui.approve, request.path_params["odd_id"], await body_json(request))

    async def download(request: Request) -> Any:
        text, media, name = await sync(gui.report_download, request.path_params["digest"],
                                       request.query_params.get("format", "json"))
        return Response(text, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    async def plan(request: Request) -> Any:
        try:
            p = float(request.query_params.get("max_failure_prob", "0.05"))
            c = float(request.query_params.get("confidence", "0.95"))
        except ValueError:
            raise ApiError(400, "max_failure_prob and confidence must be numbers") from None
        if not (0 < p < 1 and 0.5 < c < 1):
            raise ApiError(400, "need 0 < max_failure_prob < 1 and 0.5 < confidence < 1")
        return service.plan(p, c)

    async def docs_upload(request: Request) -> Any:
        from niyamic_ai.gui.docs import MAX_FILE

        data = await form(request, MAX_FILE)
        item = data.get("file")
        if item is None or not hasattr(item, "read"):
            raise ApiError(400, "attach a file in the 'file' field")
        path = str(data.get("path") or item.filename or "")
        return await sync(gui.library.add, path, item.file)

    async def docs_delete(request: Request) -> Any:
        removed = await sync(gui.library.delete, request.query_params.get("path", ""))
        return {"removed": removed}

    async def docs_search(request: Request) -> Any:
        return await sync(gui.library.search, request.query_params.get("q", "")[:200])

    async def docs_link(request: Request) -> Any:
        return await sync(gui.preview_link, request.query_params.get("path", ""))

    async def docs_download(request: Request) -> Any:
        row, target = await sync(gui.library.get, request.query_params.get("path", ""))
        return FileResponse(target, media_type="application/octet-stream",
                            filename=row["name"], content_disposition_type="attachment",
                            headers={"Content-Security-Policy": "sandbox; default-src 'none'"})

    async def preview(request: Request) -> Response:
        from niyamic_ai.gui.docs import media_type

        q = request.query_params
        try:
            row, target = await sync(gui.check_preview, q.get("path", ""), q.get("exp", ""),
                                     q.get("sig", ""))
        except (ApiError, ValueError) as exc:
            status = exc.status if isinstance(exc, ApiError) else 404
            return Response(str(getattr(exc, "message", exc)), status_code=status,
                            media_type="text/plain", headers=SECURITY_HEADERS)
        if row["preview"] == "text":
            media, csp = "text/plain; charset=utf-8", "sandbox; default-src 'none'"
        elif row["preview"] == "image":
            media, csp = media_type(row["ext"]), "sandbox; default-src 'none'"
        else:  # PDF: rendered by the browser's own viewer, which a sandbox would block
            media = "application/pdf"
            csp = "default-src 'none'; object-src 'self'; frame-ancestors 'self'"
        return FileResponse(target, media_type=media, filename=row["name"],
                            content_disposition_type="inline",
                            headers={"Content-Security-Policy": csp,
                                     "X-Frame-Options": "SAMEORIGIN",
                                     "X-Content-Type-Options": "nosniff",
                                     "Referrer-Policy": "no-referrer",
                                     "Cache-Control": "private, max-age=300"})

    async def index(request: Request) -> Response:
        return FileResponse(STATIC / "index.html", headers=SECURITY_HEADERS)

    def get(fn: Any) -> Any:
        async def handler(request: Request) -> Any:
            return await sync(fn, *request.path_params.values())
        return handler

    routes = [
        Route("/", index),
        Route("/api/info", api(get(gui.info))),
        Route("/api/plan", api(plan)),
        Route("/api/upload", api(upload), methods=["POST"]),
        Route("/api/odds", api(get(gui.ws.list_odds))),
        Route("/api/odds/{odd_id}", api(get(gui.odd))),
        Route("/api/odds/{odd_id}/approve", api(approve), methods=["POST"]),
        Route("/api/specs", api(get(gui.ws.list_specs))),
        Route("/api/specs/{specs_id}", api(get(gui.specs))),
        Route("/api/environments", api(environments), methods=["POST"]),
        Route("/api/runs", api(run), methods=["POST"]),
        Route("/api/jobs", api(get(gui.jobs))),
        Route("/api/jobs/{job_id}", api(get(service.job_status))),
        Route("/api/reports", api(get(gui.list_reports))),
        Route("/api/reports/{digest}", api(get(gui.report))),
        Route("/api/reports/{digest}/download", api(download)),
        Route("/api/docs", api(get(gui.library.tree))),
        Route("/api/docs", api(docs_delete), methods=["DELETE"]),
        Route("/api/docs/upload", api(docs_upload), methods=["POST"]),
        Route("/api/docs/search", api(docs_search)),
        Route("/api/docs/link", api(docs_link)),
        Route("/api/docs/download", api(docs_download)),
        Route("/preview", preview),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ]
    middleware = [Middleware(TrustedHostMiddleware,
                             allowed_hosts=allowed_hosts or ["127.0.0.1", "localhost"])]
    app = Starlette(routes=routes, middleware=middleware)

    async def headers_middleware(scope: Any, receive: Any, send: Any) -> None:
        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                raw = list(message.get("headers") or [])
                present = {k.lower() for k, _ in raw}
                for k, v in SECURITY_HEADERS.items():
                    if k.lower().encode() not in present:
                        raw.append((k.lower().encode(), v.encode()))
                message = {**message, "headers": raw}
            await send(message)
        await app(scope, receive, send_with_headers if scope["type"] == "http" else send)

    return headers_middleware


def serve(args: Any) -> int:
    import sys

    from niyamic_ai.mcp.server import _is_loopback
    from niyamic_ai.secrets import RedactingFilter

    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(RedactingFilter())
    logging.basicConfig(level="INFO", handlers=[handler], force=True)
    secret = get_secret(TOKEN_NAME, required=False)
    token = secret.reveal() if secret is not None else None
    if token is None and not _is_loopback(args.host):
        print(f"refusing to serve on {args.host} without the {TOKEN_NAME} secret",
              file=sys.stderr)
        return 2
    if token is not None and len(token) < 32:
        print(f"{TOKEN_NAME} must be at least 32 characters", file=sys.stderr)
        return 2
    hosts = ["127.0.0.1", "localhost", args.host, *args.allowed_host]
    service = NiyamicAiService(Workspace(Path(args.root), policies_file=args.policies),
                           max_concurrent=args.max_concurrent)
    app = create_app(service, token=token, allowed_hosts=sorted(set(hosts)))
    print(f"Niyamic-ai GUI on http://{args.host}:{args.port}/ (workspace {service.ws.root})"
          + ("; API token required" if token else ""), file=sys.stderr)
    try:
        import uvicorn

        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        service.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    from niyamic_ai.gui.options import add_arguments

    p = argparse.ArgumentParser(prog="niyamic-ai-gui", description="The Niyamic-ai web GUI.")
    add_arguments(p)
    return serve(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
