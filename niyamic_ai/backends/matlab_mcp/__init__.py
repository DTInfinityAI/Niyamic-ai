# SPDX-License-Identifier: Apache-2.0
"""Run a generated MATLAB model through the MATLAB MCP server (``matlab_mcp`` backend).

Niyamic-ai is an MCP *client* here. Scenarios run in batches, one ``run_matlab_file`` call per
batch: Niyamic-ai writes a JSON request next to a copy of the bundle's driver script, the model
writes one CSV trace per scenario, and Niyamic-ai scores the traces with its own STL monitors.
MATLAB never decides PASS or FAIL.

Before the first batch Niyamic-ai records the MATLAB release and toolboxes
(``detect_matlab_toolboxes``) in the bundle manifest and the report. Unless disabled, it then
runs the bundle's model tests (``run_matlab_test_file``). Those check the model, not the
policy, and a failing model stops the evaluation.

Where MATLAB runs:

- **locally**: Niyamic-ai starts the MATLAB MCP server over stdio. The command comes from the run
  config's ``server_command`` or the ``NIYAMIC_AI_MATLAB_MCP`` environment variable.
- **on a worker VM**: Niyamic-ai posts each batch to a Niyamic-ai MATLAB worker
  (:mod:`niyamic_ai.backends.matlab_mcp.worker`) at ``worker_url`` or
  ``$NIYAMIC_AI_MATLAB_WORKER``. The
  worker accepts data only and runs its own copy of the model templates. The MATLAB MCP server
  stays stdio-only on the worker.

Neither the command nor the worker URL can come from an MCP tool argument.
"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any

from niyamic_ai.backends.base import Backend
from niyamic_ai.backends.matlab_mcp.client import (
    COMMAND_ENV,
    MatlabMCPClient,
    MatlabMCPError,
    server_command,
)
from niyamic_ai.backends.matlab_mcp.ecm import CONTROLLER_KEYS
from niyamic_ai.backends.matlab_mcp.executor import (
    WORKER_CA_ENV,
    WORKER_ENV,
    LocalExecutor,
    RemoteExecutor,
    check_batch,
    read_trace,
)
from niyamic_ai.envbuild import EnvironmentBundle, build_for_odd, load_bundle
from niyamic_ai.envbuild.base import record_tools
from niyamic_ai.ledger import sha256_of
from niyamic_ai.odd.model import ODD

# Environment variables MATLAB needs that are not secrets: licence location and display.
DEFAULT_PASS_ENV = ("MLM_LICENSE_FILE", "LM_LICENSE_FILE", "DISPLAY")
SERVER_ENV_PREFIX = "MW_MCP_SERVER_"  # the MATLAB MCP server's own settings


def controller_settings(policy: Any) -> dict[str, float]:
    """The policy's controller settings, from its ``matlab_params()``; data only."""
    getter = getattr(policy, "matlab_params", None)
    if not callable(getter):
        raise TypeError("a matlab_mcp policy must define matlab_params() returning the "
                        f"controller settings: {', '.join(CONTROLLER_KEYS)}")
    raw = dict(getter())
    missing = [k for k in CONTROLLER_KEYS if k not in raw]
    unknown = sorted(set(raw) - set(CONTROLLER_KEYS))
    if missing or unknown:
        raise ValueError(f"matlab_params(): missing {missing}, unknown {unknown}")
    out = {}
    for k in CONTROLLER_KEYS:
        v = raw[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"matlab_params()[{k!r}] must be a finite number")
        out[k] = float(v)
    return out


class MatlabMCPBackend(Backend):
    """Scenarios run in batches on a generated MATLAB model; traces scored in Python.

    Options:
        env: path to an environment bundle (``.niyamic-ai/envs/<hash>``), or
        env_hash: a bundle's hash under ``envs_dir`` (default ``.niyamic-ai/envs``), or
        build: environment options (``cell``: a YAML file or mapping of cell constants,
            ``model``, ``dt_s``, ``horizon_s``) to build or reuse the bundle for the ODD
            under test in ``envs_dir``.
        server_command: the MATLAB MCP server command line (default: ``$NIYAMIC_AI_MATLAB_MCP``).
        worker_url: a Niyamic-ai MATLAB worker instead (default: ``$NIYAMIC_AI_MATLAB_WORKER``); an
            explicit ``server_command`` wins over both.
        worker_auth: ``token`` (the ``NIYAMIC_AI_WORKER_TOKEN`` secret, default) or ``entra``.
        worker_scope: the Entra scope for ``worker_auth: entra``.
        worker_ca: CA bundle for the worker's certificate
            (default ``$NIYAMIC_AI_MATLAB_WORKER_CA``).
        batch_size: scenarios per ``run_matlab_file`` call (default 50).
        timeout_s: limit for one call (default 3600).
        parallel: run a batch with ``parfor`` (needs Parallel Computing Toolbox).
        run_model_tests: run the bundle's MATLAB model tests first (default true).
        work_dir: where batch requests and traces are written (default: a ``work`` folder
            in the bundle's parent ``.niyamic-ai`` directory).
        pass_env: environment variables passed to the server (default: licence and display
            settings; never pass secrets here). ``MW_MCP_SERVER_*`` settings always pass.
    """

    name = "matlab_mcp"

    def __init__(self, env: str | None = None, env_hash: str | None = None,
                 build: dict[str, Any] | None = None, envs_dir: str = ".niyamic-ai/envs",
                 base_dir: str | None = None, server_command: str | list[str] | None = None,
                 batch_size: int = 50, timeout_s: float = 3600.0, parallel: bool = False,
                 run_model_tests: bool = True, work_dir: str | None = None,
                 pass_env: list[str] | None = None, startup_timeout_s: float = 300.0,
                 worker_url: str | None = None, worker_auth: str = "token",
                 worker_scope: str | None = None, worker_ca: str | None = None):
        if sum(x is not None for x in (env, env_hash, build)) != 1:
            raise ValueError("matlab_mcp needs exactly one of env (a bundle path), env_hash "
                             "or build (environment options)")
        if env_hash is not None and not re.fullmatch(r"[0-9a-f]{24}", str(env_hash)):
            raise ValueError("env_hash must be a 24-character hex bundle hash")
        self.envs_dir = Path(envs_dir)
        self.base_dir = Path(base_dir) if base_dir else Path.cwd()
        self.build_options = build
        self.bundle_path: Path | None = (Path(env) if env else self.envs_dir / str(env_hash)
                                         if env_hash else None)
        self.command = server_command
        self.batch_size = max(1, int(batch_size))
        self.timeout_s = float(timeout_s)
        self.parallel = bool(parallel)
        self.run_model_tests = bool(run_model_tests)
        self.work_dir = Path(work_dir) if work_dir else None
        self.pass_env = list(DEFAULT_PASS_ENV if pass_env is None else pass_env)
        self.startup_timeout_s = float(startup_timeout_s)
        if server_command is None and worker_url is None:
            worker_url = os.environ.get(WORKER_ENV) or None
        self.executor: LocalExecutor | RemoteExecutor | None = None
        if worker_url is not None and server_command is None:
            self.executor = RemoteExecutor(
                worker_url, auth=worker_auth, scope=worker_scope,
                ca=worker_ca or os.environ.get(WORKER_CA_ENV) or None, timeout_s=self.timeout_s)
        self.bundle: EnvironmentBundle | None = None
        self.matlab: dict[str, Any] = {}
        self.model_tests: dict[str, Any] = {"run": False}
        self._traces: dict[str, dict[str, list[float]]] = {}
        self._errors: dict[str, str] = {}
        self._batches = 0

    # --- lifecycle --------------------------------------------------------------------

    def bind(self, odd: ODD) -> None:
        super().bind(odd)
        if self.build_options is not None:
            self.bundle = build_for_odd(odd, self.build_options, self.envs_dir, self.base_dir)
        else:
            assert self.bundle_path is not None
            self.bundle = load_bundle(self.bundle_path)
        if self.bundle.manifest["backend"] != self.name:
            raise ValueError(f"bundle {self.bundle.hash} is for {self.bundle.manifest['backend']}")
        built_for = self.bundle.manifest["odd"]["sha256"]
        if built_for != sha256_of(odd.to_dict()):
            raise ValueError(f"bundle {self.bundle.hash} was built for a different ODD "
                             f"({self.bundle.manifest['odd']['name']}); rebuild it")
        if self.executor is None:
            env = {k: v for k, v in os.environ.items()
                   if k in self.pass_env or k.startswith(SERVER_ENV_PREFIX)}
            self.executor = LocalExecutor(
                server_command(self.command), env=env, timeout_s=self.timeout_s,
                startup_timeout_s=self.startup_timeout_s, work_dir=self.work_dir,
                run_model_tests=self.run_model_tests)
        tools = self.executor.start()
        try:
            self.matlab = tools["matlab"]
            record_tools(self.bundle, tools)
            if self.run_model_tests:
                self.model_tests = self.executor.model_tests(self.bundle)
                if not self.model_tests.get("passed"):
                    raise MatlabMCPError(
                        "the model's own unit tests failed, so no verdict on the policy is "
                        "possible:\n" + str(self.model_tests.get("output", "")))
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.executor is not None:
            self.executor.close()

    # --- batches ----------------------------------------------------------------------

    def prepare(self, scenarios: list[dict[str, Any]], policy: Any) -> None:
        """Run ``scenarios`` in MATLAB in batches; keep their traces or errors."""
        ctrl = controller_settings(policy)
        for start in range(0, len(scenarios), self.batch_size):
            self._run_batch(scenarios[start:start + self.batch_size], ctrl)

    def _model_inputs(self, scenario: dict[str, Any]) -> dict[str, Any]:
        assert self.bundle is not None
        mapping = self.bundle.params["inputs"]
        out = {}
        for key, value in scenario["params"].items():
            if key in mapping:
                out[mapping[key]] = value if isinstance(value, str) else float(value)
        return out

    def _run_batch(self, batch: list[dict[str, Any]], ctrl: dict[str, float]) -> None:
        assert self.executor is not None and self.bundle is not None
        self._batches += 1
        names = {f"s{i:05d}": sc["id"] for i, sc in enumerate(batch)}
        scenarios = check_batch([{"id": key, "seed": int(sc["seed"]) % 2**32,
                                  "inputs": self._model_inputs(sc), "controller": ctrl}
                                 for key, sc in zip(names, batch, strict=True)])
        results = self.executor.run_batch(self.bundle, scenarios, self.parallel)
        for key, scenario_id in names.items():
            res = results.get(key) or {"ok": False, "error": "no result for this scenario"}
            if res.get("ok"):
                self._traces[scenario_id] = res["trace"]
            else:
                self._errors[scenario_id] = str(res.get("error", ""))

    def build(self, scenario: dict) -> object:
        if scenario["id"] not in self._traces and scenario["id"] not in self._errors:
            raise RuntimeError("scenario was not prepared (the harness runs batches first)")
        return scenario["id"]

    def rollout(self, env: object, policy: object, seed: int) -> dict:
        scenario_id = str(env)
        if scenario_id in self._errors:
            raise RuntimeError(self._errors.pop(scenario_id))
        return self._traces.pop(scenario_id)

    # --- reporting --------------------------------------------------------------------

    def config(self) -> dict[str, Any]:
        out: dict[str, Any] = {"batch_size": self.batch_size, "parallel": self.parallel,
                               "timeout_s": self.timeout_s, "batches": self._batches}
        if self.executor is not None:
            out["executor"] = self.executor.describe()
            out["server"] = out["executor"].get("server")
        if self.bundle is not None:
            m = self.bundle.manifest
            out["environment"] = {"hash": self.bundle.hash, "builder": m["builder"],
                                  "template_version": m["template_version"],
                                  "files": m["files"], "ontology": m["ontology"]}
        out["matlab"] = self.matlab
        out["model_tests"] = self.model_tests
        return out


__all__ = ["COMMAND_ENV", "MatlabMCPBackend", "MatlabMCPClient", "MatlabMCPError",
           "controller_settings", "read_trace", "server_command"]
