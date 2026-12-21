# SPDX-License-Identifier: Apache-2.0
"""The PDP as a small HTTP service (standard library only).

Endpoints (JSON in, JSON out):

* ``POST /v1/decide``    body: an intent. Returns the decision.
* ``POST /v1/executed``  body: ``{"intent": {...}, "decision_id": "...", "t": 123.0}``.
  Report an action that ran, so temporal rules count it.
* ``POST /v1/metrics``   body: ``{"metrics": {"error_rate": 0.01}, "tags": {"resource":
  "deploy/checkout"}, "t": 123.0}``.
* ``GET /v1/policy``     the enforcing (and shadow) policy name and version.
* ``GET /healthz``

It listens on 127.0.0.1 by default. When ``NIYAMIC_AI_PDP_TOKEN`` is set (environment
or secrets file), every request except ``/healthz`` needs ``Authorization: Bearer
<token>``. A request the PDP cannot parse or validate is answered with HTTP 400 and
``"decision": "deny"``, so a caller that ignores status codes still fails closed.
"""
from __future__ import annotations

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from niyamic_ai.pdp.engine import PolicyDecisionPoint
from niyamic_ai.pdp.model import PolicyError
from niyamic_ai.secrets import get_secret

TOKEN_ENV = "NIYAMIC_AI_PDP_TOKEN"
MAX_BODY = 64 * 1024


def make_server(pdp: PolicyDecisionPoint, host: str = "127.0.0.1", port: int = 8282,
                token: str | None = None) -> ThreadingHTTPServer:
    if token is None:
        secret = get_secret(TOKEN_ENV, required=False)
        token = secret.reveal() if secret else None
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        server_version = "niyamic-ai-pdp"

        def log_message(self, fmt: str, *args: Any) -> None:  # no request bodies in logs
            pass

        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self) -> bool:
            if not token:
                return True
            got = self.headers.get("Authorization", "")
            return hmac.compare_digest(got.encode(), f"Bearer {token}".encode())

        def _body(self) -> Any:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise PolicyError(f"request body over {MAX_BODY} bytes")
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/healthz":
                return self._send(200, {"ok": True})
            if not self._authorized():
                return self._send(401, {"error": "unauthorized"})
            if self.path == "/v1/policy":
                out = {"policy": {"name": pdp.policy.name, "version": pdp.policy.version}}
                if pdp.shadow is not None:
                    out["shadow"] = {"name": pdp.shadow.name, "version": pdp.shadow.version}
                return self._send(200, out)
            return self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                return self._send(401, {"decision": "deny", "error": "unauthorized"})
            try:
                body = self._body()
                if not isinstance(body, dict):
                    raise PolicyError("the body must be a JSON object")
                with lock:
                    if self.path == "/v1/decide":
                        return self._send(200, pdp.decide(body).to_dict())
                    if self.path == "/v1/executed":
                        pdp.executed(body.get("intent") or {}, _t(body),
                                     body.get("decision_id"))
                        return self._send(200, {"ok": True})
                    if self.path == "/v1/metrics":
                        pdp.observe(body.get("metrics") or {}, _t(body), body.get("tags"))
                        return self._send(200, {"ok": True})
                return self._send(404, {"error": "not found"})
            except (PolicyError, ValueError, TypeError) as e:
                return self._send(400, {"decision": "deny", "error": str(e)})

    return ThreadingHTTPServer((host, port), Handler)


def _t(body: dict[str, Any]) -> float | None:
    t = body.get("t")
    if t is None:
        return None
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        raise PolicyError("t must be a number of seconds")
    return float(t)
