# SPDX-License-Identifier: Apache-2.0
"""Where a batch of scenarios runs: here (:class:`LocalExecutor`) or on a worker VM
(:class:`RemoteExecutor`).

Both take the same batch: scenario data (model inputs, controller settings, seed) for one
environment bundle. They return per-scenario traces or errors. The local executor drives the
MATLAB MCP server over stdio. The remote executor posts the batch to a Niyamic-ai MATLAB worker
(:mod:`niyamic_ai.backends.matlab_mcp.worker`), which runs a local executor next to MATLAB. Either
way the MATLAB MCP server is only reached over stdio by a Niyamic-ai process on its own machine.

Batches carry data only. :func:`check_batch` and :func:`check_params` define what a batch may
contain; the worker applies them to everything it receives.
"""
from __future__ import annotations

import csv
import json
import math
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from niyamic_ai.backends.matlab_mcp.client import MatlabMCPClient, MatlabMCPError
from niyamic_ai.backends.matlab_mcp.ecm import CONTROLLER_KEYS
from niyamic_ai.envbuild import EnvironmentBundle
from niyamic_ai.envbuild.matlab_ecm import (
    CATEGORICAL_INPUTS,
    MODEL_INPUTS,
    NUMERIC_INPUTS,
    SIGNALS,
    check_cell,
)
from niyamic_ai.secrets import redact

DRIVER = "niyamic_ai_run_batch.m"
MODEL_TESTS = "test_niyamic_ai_ecm.m"
REQUIRED_TOOLS = ("run_matlab_file", "detect_matlab_toolboxes")
SCENARIO_KEY = re.compile(r"^s\d{5}$")
MAX_BATCH = 1000

Results = dict[str, dict[str, Any]]  # key -> {"ok": bool, "error": str, "trace": {...}}


class BatchError(ValueError):
    """A batch or parameter file that is not pure, well-formed data."""


def read_trace(path: Path) -> dict[str, list[float]]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"{path.name} is empty")
    return {key: [float(r[key]) for r in rows] for key in rows[0]}


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or \
            not math.isfinite(value):
        raise BatchError(f"{what} must be a finite number")
    return float(value)


def check_params(params: Any) -> dict[str, Any]:
    """The bundle's ``params.json``, checked field by field: data the model reads, no more."""
    if not isinstance(params, dict):
        raise BatchError("params must be an object")
    from niyamic_ai.envbuild.matlab_ecm import MODEL_TESTS as TEST_FILES

    allowed = {"model", "model_tests", "cell", "dt_s", "horizon_s", "inputs", "signals",
               "note", "simscape"}
    unknown = sorted(set(params) - allowed)
    if unknown:
        raise BatchError(f"unknown params fields {unknown}")
    model = params.get("model")
    if model not in TEST_FILES:
        raise BatchError(f"params.model must be one of {sorted(TEST_FILES)}")
    if params.get("model_tests") != TEST_FILES[model]:
        raise BatchError(f"params.model_tests must be {TEST_FILES[model]} for {model}")
    simscape = None
    if model == "simscape_battery":
        from niyamic_ai.envbuild.simscape import check_names

        if not isinstance(params.get("simscape"), dict):
            raise BatchError("params.simscape is required for simscape_battery")
        try:
            simscape = check_names(params["simscape"])
        except ValueError as exc:
            raise BatchError(str(exc)) from None
        if simscape != params["simscape"]:
            raise BatchError("params.simscape must be complete and canonical")
    elif "simscape" in params:
        raise BatchError("params.simscape applies to simscape_battery only")
    dt, horizon = _number(params.get("dt_s"), "dt_s"), _number(params.get("horizon_s"),
                                                               "horizon_s")
    if not (0 < dt <= 600 and 0 < horizon <= 86400 and horizon / dt <= 100000):
        raise BatchError("dt_s or horizon_s out of bounds")
    inputs = params.get("inputs")
    if not isinstance(inputs, dict) or not all(
            isinstance(k, str) and len(k) <= 64 and v in MODEL_INPUTS for k, v in inputs.items()):
        raise BatchError("params.inputs must map parameter names to model inputs")
    if params.get("signals") != list(SIGNALS):
        raise BatchError(f"params.signals must be {list(SIGNALS)}")
    note = params.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise BatchError("params.note must be a short string")
    try:
        cell = check_cell(dict(params.get("cell") or {}))
    except ValueError as exc:
        raise BatchError(str(exc)) from None
    out = {"model": model, "model_tests": TEST_FILES[model], "cell": cell, "dt_s": dt,
           "horizon_s": horizon, "inputs": dict(inputs), "signals": list(SIGNALS),
           "note": note}
    if simscape is not None:
        out["simscape"] = simscape
    return out


def check_batch(scenarios: Any) -> list[dict[str, Any]]:
    """Scenario entries: ``{id: sNNNNN, seed, inputs: {model input: value}, controller}``."""
    if not isinstance(scenarios, list) or not 0 < len(scenarios) <= MAX_BATCH:
        raise BatchError(f"scenarios must be a list of 1 to {MAX_BATCH} entries")
    out, seen = [], set()
    for sc in scenarios:
        if not isinstance(sc, dict) or set(sc) != {"id", "seed", "inputs", "controller"}:
            raise BatchError("each scenario has exactly id, seed, inputs and controller")
        key = sc["id"]
        if not isinstance(key, str) or not SCENARIO_KEY.match(key) or key in seen:
            raise BatchError("scenario ids must be unique and look like s00000")
        seen.add(key)
        seed = sc["seed"]
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
            raise BatchError("seed must be an integer in [0, 2^32)")
        inputs = sc["inputs"]
        if not isinstance(inputs, dict) or set(inputs) != set(MODEL_INPUTS):
            raise BatchError(f"inputs must set exactly {sorted(MODEL_INPUTS)}")
        clean: dict[str, Any] = {}
        for name in NUMERIC_INPUTS:
            clean[name] = _number(inputs[name], f"inputs.{name}")
        for name, values in CATEGORICAL_INPUTS.items():
            if inputs[name] not in values:
                raise BatchError(f"inputs.{name} must be one of {list(values)}")
            clean[name] = inputs[name]
        ctrl = sc["controller"]
        if not isinstance(ctrl, dict) or set(ctrl) != set(CONTROLLER_KEYS):
            raise BatchError(f"controller must set exactly {list(CONTROLLER_KEYS)}")
        out.append({"id": key, "seed": seed, "inputs": clean,
                    "controller": {k: _number(ctrl[k], f"controller.{k}")
                                   for k in CONTROLLER_KEYS}})
    return out


def parse_test_output(ok: bool, text: str) -> dict[str, Any]:
    failed = re.search(r"(\d+)\s+Failed", text)
    passed = ok and not (failed and int(failed.group(1)) > 0)
    return {"run": True, "passed": passed, "output": redact(text)[-2000:]}


class LocalExecutor:
    """Runs batches through a MATLAB MCP server started over stdio on this machine."""

    kind = "local"

    def __init__(self, command: list[str], *, env: dict[str, str] | None = None,
                 timeout_s: float = 3600.0, startup_timeout_s: float = 300.0,
                 work_dir: Path | None = None, run_model_tests: bool = True):
        self.command = command
        self.env = env or {}
        self.timeout_s = timeout_s
        self.startup_timeout_s = startup_timeout_s
        self.work_dir = work_dir
        self.run_model_tests = run_model_tests
        self.client: MatlabMCPClient | None = None

    def describe(self) -> dict[str, Any]:
        return {"kind": self.kind,
                "server": Path(self.command[0]).name if self.command else None}

    def start(self) -> dict[str, Any]:
        self.client = MatlabMCPClient(self.command, env=self.env,
                                      startup_timeout_s=self.startup_timeout_s).start()
        try:
            self._check_tools()
            ok, text = self.client.call("detect_matlab_toolboxes", {}, self.timeout_s)
        except BaseException:
            self.close()
            raise
        return {"matlab_mcp_server": sorted(self.client.tools),
                "matlab": {"toolboxes_ok": ok, "detected": redact(text)[:4000]}}

    def _check_tools(self) -> None:
        assert self.client is not None
        missing = [t for t in REQUIRED_TOOLS if t not in self.client.tools]
        if self.run_model_tests and "run_matlab_test_file" not in self.client.tools:
            missing.append("run_matlab_test_file")
        if missing:
            raise MatlabMCPError(f"the MATLAB MCP server has no tool(s) {missing}; it offers "
                                 f"{sorted(self.client.tools)}")
        props = self.client.tools["run_matlab_file"].get("properties") or {}
        if "script_path" not in props:
            raise MatlabMCPError("run_matlab_file does not take script_path; this MATLAB MCP "
                                 f"server version is not supported (arguments: {sorted(props)})")

    def model_tests(self, bundle: EnvironmentBundle) -> dict[str, Any]:
        assert self.client is not None
        script = str(bundle.file(bundle.params.get("model_tests", MODEL_TESTS)).resolve())
        ok, text = self.client.call("run_matlab_test_file", {"script_path": script},
                                    self.timeout_s)
        return parse_test_output(ok, text)

    def run_batch(self, bundle: EnvironmentBundle, scenarios: list[dict[str, Any]],
                  parallel: bool) -> Results:
        assert self.client is not None
        work = (self.work_dir or bundle.path.parent.parent / "work") / bundle.hash
        folder = work / f"batch-{uuid.uuid4().hex[:12]}"
        folder.mkdir(parents=True)
        request = {"bundle_dir": str(bundle.path.resolve()),
                   "params_file": str(bundle.file("params.json").resolve()),
                   "out_dir": str(folder.resolve()), "parallel": bool(parallel),
                   "scenarios": scenarios}
        (folder / "request.json").write_text(json.dumps(request, indent=1), "utf-8")
        shutil.copyfile(bundle.file(DRIVER), folder / DRIVER)
        try:
            ok, text = self.client.call("run_matlab_file",
                                        {"script_path": str((folder / DRIVER).resolve())},
                                        self.timeout_s)
        except MatlabMCPError as exc:
            ok, text = False, str(exc)
        status: dict[str, Any] = {}
        status_file = folder / "status.json"
        if status_file.is_file():
            entries = json.loads(status_file.read_text("utf-8") or "[]")
            status = {e["id"]: e for e in ([entries] if isinstance(entries, dict) else entries)}
        results: Results = {}
        for sc in scenarios:
            key, entry = sc["id"], status.get(sc["id"])
            if entry is None:
                results[key] = {"ok": False, "error": redact(
                    "MATLAB produced no result for this scenario"
                    + ("" if ok else f": {text.strip()[-500:]}"))}
            elif not entry.get("ok"):
                results[key] = {"ok": False,
                                "error": redact(f"MATLAB error: {entry.get('error', '')}")}
            else:
                try:
                    results[key] = {"ok": True, "trace": read_trace(folder / f"{key}.csv")}
                except (OSError, ValueError, KeyError) as exc:
                    results[key] = {"ok": False, "error": redact(f"unreadable trace: {exc}")}
        return results

    def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None


WORKER_ENV = "NIYAMIC_AI_MATLAB_WORKER"
WORKER_TOKEN = "NIYAMIC_AI_WORKER_TOKEN"
WORKER_CA_ENV = "NIYAMIC_AI_MATLAB_WORKER_CA"


def bundle_payload(bundle: EnvironmentBundle) -> dict[str, Any]:
    m = bundle.manifest
    return {"hash": bundle.hash, "builder": m["builder"],
            "template_version": m["template_version"], "files": m["files"],
            "params": bundle.params}


class RemoteExecutor:
    """Runs batches on a Niyamic-ai MATLAB worker over HTTPS (bearer token or Entra ID).

    The worker URL must be ``https://``, except on a loopback address. ``ca`` is a CA bundle
    for a worker certificate from a private CA. With ``auth="entra"`` the token comes from
    ``DefaultAzureCredential`` for ``scope`` (needs the ``[azure]`` extra); otherwise from
    the ``NIYAMIC_AI_WORKER_TOKEN`` secret.
    """

    kind = "remote"

    def __init__(self, url: str, *, auth: str = "token", scope: str | None = None,
                 ca: str | None = None, timeout_s: float = 3600.0):
        from urllib.parse import urlparse

        parsed = urlparse(url)
        host = parsed.hostname or ""
        loopback = host in ("localhost", "127.0.0.1", "::1")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
            raise ValueError("the MATLAB worker URL must be https:// (http only on loopback)")
        if auth not in ("token", "entra"):
            raise ValueError("worker auth must be token or entra")
        if auth == "entra" and not scope:
            raise ValueError("worker auth entra needs worker_scope, e.g. api://niyamic-ai-worker/.default")
        self.url = url.rstrip("/")
        self.auth, self.scope, self.ca, self.timeout_s = auth, scope, ca, timeout_s
        self._credential: Any = None

    def describe(self) -> dict[str, Any]:
        from urllib.parse import urlparse

        return {"kind": self.kind, "worker": urlparse(self.url).hostname, "auth": self.auth}

    def _headers(self) -> dict[str, str]:
        from niyamic_ai.secrets import get_secret

        if self.auth == "entra":
            if self._credential is None:
                from azure.identity import DefaultAzureCredential

                self._credential = DefaultAzureCredential()
            token = self._credential.get_token(self.scope).token
        else:
            secret = get_secret(WORKER_TOKEN, required=False)
            if secret is None:
                raise MatlabMCPError(f"the MATLAB worker needs the {WORKER_TOKEN} secret")
            token = secret.reveal()
        return {"Authorization": f"Bearer {token}"}

    def _post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        import ssl
        import urllib.error
        import urllib.request

        context = ssl.create_default_context(cafile=self.ca) if self.url.startswith(
            "https://") else None
        request = urllib.request.Request(
            self.url + path, data=json.dumps(body or {}).encode(), method="POST",
            headers={**self._headers(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s,
                                        context=context) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            detail = ""
            if exc.headers.get("Content-Type", "").startswith("application/json"):
                detail = exc.read()[:500].decode("utf-8", "replace")
            raise MatlabMCPError(redact(f"MATLAB worker {path}: HTTP {exc.code} {detail}")
                                 ) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise MatlabMCPError(f"MATLAB worker unreachable: {type(exc).__name__}") from None

    def start(self) -> dict[str, Any]:
        info = self._post("/v1/info")
        return {"matlab_mcp_server": info.get("matlab_mcp_server", []),
                "matlab": info.get("matlab", {}), "worker": info.get("worker", {})}

    def model_tests(self, bundle: EnvironmentBundle) -> dict[str, Any]:
        return self._post("/v1/model-tests", {"bundle": bundle_payload(bundle)})

    def run_batch(self, bundle: EnvironmentBundle, scenarios: list[dict[str, Any]],
                  parallel: bool) -> Results:
        try:
            out = self._post("/v1/batch", {"bundle": bundle_payload(bundle),
                                           "scenarios": scenarios, "parallel": bool(parallel)})
        except MatlabMCPError as exc:
            return {sc["id"]: {"ok": False, "error": str(exc)} for sc in scenarios}
        return out["results"]

    def close(self) -> None:
        self._credential = None
