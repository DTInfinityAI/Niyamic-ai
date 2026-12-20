# SPDX-License-Identifier: Apache-2.0
"""OpenJev adapter: typed questions about a turn, answered in one batched call.

Wire contract (JSON over HTTPS)::

    GET  {endpoint}/v1/info  -> {"name": ..., "version": ..., "licence": "Apache-2.0"}
    POST {endpoint}/v1/judge
         {"turn": {...}, "history": [...], "questions": [{"id", "type", "text", "choices"?}]}
      -> {"model": {"name", "version", "licence"},
          "answers": {"<id>": {"p": 0.93}                       # yes_no
                       | {"probs": {"<choice>": 0.7, ...}}       # choice
                       | {"score": 0.4}}}                        # score

Licence guard: only builds whose licence is MIT or Apache-2.0 are used. A
CC BY-NC build is refused because its non-commercial clause forbids use in a
commercial contact centre; any other or missing licence is refused too. The guard
runs on ``/v1/info`` at start-up and again on every response, so a build swapped
behind the endpoint is caught on the next turn.

The API key, if any, is read from ``NIYAMIC_AI_OPENJEV_API_KEY`` and sent only as an
``Authorization`` header; it is never logged or written to decision records.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Callable, Sequence

from niyamic_ai.signals.base import Catalogue, ModelInfo, Question, SignalProvider, Turn

ALLOWED_LICENCES = {"mit": "MIT", "apache-2.0": "Apache-2.0"}
_ALIASES = {
    "apache 2.0": "apache-2.0",
    "apache-2": "apache-2.0",
    "apache2": "apache-2.0",
    "apache license 2.0": "apache-2.0",
    "mit license": "mit",
}

Transport = Callable[[str, str, dict | None, dict], dict]


class LicenceError(RuntimeError):
    """The OpenJev build's licence is not allowed."""


class OpenJevError(RuntimeError):
    """The OpenJev endpoint failed or answered outside the contract."""


def check_licence(licence: str | None) -> str:
    """Return the normalised SPDX id, or raise :class:`LicenceError` saying why."""
    if not licence:
        raise LicenceError("the OpenJev build does not state a licence; refusing to use it")
    key = licence.strip().lower()
    key = _ALIASES.get(key, key)
    if key in ALLOWED_LICENCES:
        return ALLOWED_LICENCES[key]
    if key.startswith("cc-by-nc") or key.startswith("cc by-nc") or "noncommercial" in key:
        raise LicenceError(
            f"refusing OpenJev build licensed {licence!r}: CC BY-NC forbids commercial use, "
            "and Niyamic-ai runs in commercial contact centres. Use an MIT or Apache-2.0 build."
        )
    raise LicenceError(
        f"refusing OpenJev build licensed {licence!r}: only MIT or Apache-2.0 builds are allowed"
    )


def _urllib_transport(method: str, url: str, body: dict | None, headers: dict) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        timeout = float(os.environ.get("NIYAMIC_AI_OPENJEV_TIMEOUT", "2"))
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return json.loads(r.read().decode())
    except Exception as e:  # network, HTTP or JSON error
        raise OpenJevError(f"{method} {url} failed: {type(e).__name__}") from e


class OpenJevProvider(SignalProvider):
    def __init__(
        self,
        catalogue: Catalogue,
        endpoint: str | None = None,
        transport: Transport | None = None,
        api_key_env: str = "NIYAMIC_AI_OPENJEV_API_KEY",
    ) -> None:
        super().__init__(catalogue)
        self.endpoint = (endpoint or os.environ.get("NIYAMIC_AI_OPENJEV_URL", "")).rstrip("/")
        if not self.endpoint:
            raise OpenJevError("set NIYAMIC_AI_OPENJEV_URL or pass endpoint=")
        if not (self.endpoint.startswith("https://") or self.endpoint.startswith("http://localhost")
                or self.endpoint.startswith("http://127.0.0.1")):
            raise OpenJevError("OpenJev endpoint must use https (plain http only for localhost)")
        self._transport = transport or _urllib_transport
        self._key_env = api_key_env
        info = self._call("GET", "/v1/info", None)
        self._model = ModelInfo(
            str(info.get("name", "openjev")),
            str(info.get("version", "unknown")),
            check_licence(info.get("licence")),
        )

    @property
    def model(self) -> ModelInfo:
        return self._model

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        key = os.environ.get(self._key_env)
        if key:
            h["Authorization"] = f"Bearer {key}"
        return h

    def _call(self, method: str, path: str, body: dict | None) -> dict:
        out = self._transport(method, self.endpoint + path, body, self._headers())
        if not isinstance(out, dict):
            raise OpenJevError(f"{path}: expected a JSON object")
        return out

    def _answer(self, turn: Turn, history: Sequence[Turn], questions: list[Question]):
        body = {
            "turn": turn.to_dict(),
            "history": [h.to_dict() for h in history[-12:]],
            "questions": [q.to_wire() for q in questions],
        }
        resp = self._call("POST", "/v1/judge", body)
        m = resp.get("model") or {}
        licence = check_licence(m.get("licence"))
        self._model = ModelInfo(str(m.get("name", self._model.name)),
                                str(m.get("version", self._model.version)), licence)
        answers = resp.get("answers")
        if not isinstance(answers, dict):
            raise OpenJevError("/v1/judge: missing 'answers'")
        out: dict[str, float] = {}
        for q in questions:
            a = answers.get(q.signal)
            if not isinstance(a, dict):
                raise OpenJevError(f"/v1/judge: no answer for {q.signal!r}")
            if q.kind == "yes_no":
                v = a.get("p")
            elif q.kind == "choice":
                v = (a.get("probs") or {}).get(q.positive)
            else:
                v = a.get("score")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise OpenJevError(f"/v1/judge: answer for {q.signal!r} is not a number")
            if q.kind != "score" and not 0.0 <= v <= 1.0:
                raise OpenJevError(f"/v1/judge: probability for {q.signal!r} outside [0, 1]")
            out[q.signal] = float(v)
        return out
