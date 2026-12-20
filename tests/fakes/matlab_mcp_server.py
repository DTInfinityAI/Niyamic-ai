# SPDX-License-Identifier: Apache-2.0
"""A stand-in for the MATLAB MCP server, for tests: same tool names and arguments, no MATLAB.

``run_matlab_file`` understands exactly one script, Niyamic-ai's batch driver: it reads the
``request.json`` next to it and simulates each scenario with the Python reference model
(:mod:`niyamic_ai.backends.matlab_mcp.ecm`), writing the same CSV traces and ``status.json``.
``run_matlab_test_file`` runs equivalent checks on the reference model.

For ``model: simscape_battery`` bundles the fake also runs the Python reference: there is no
Simscape here. That exercises Niyamic-ai's plumbing for the Simscape model (bundle, names data,
batches, model tests), not the Simscape plant itself, whose gates run only on real MATLAB.

Fault injection for tests, through environment variables:
    FAKE_MATLAB_FAIL_IDS     comma-separated request ids reported as MATLAB errors
    FAKE_MATLAB_FAIL_TESTS   "1" to make the model tests fail
    FAKE_MATLAB_LOG          file to append each tool call to (name and arguments)

Run: python tests/fakes/matlab_mcp_server.py   (stdio transport)
"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from niyamic_ai.backends.matlab_mcp.ecm import simulate

server = MCPServer("fake-matlab-mcp-server")
SIGNALS = ("time", "v_cell", "t_cell", "i_cell", "i_charge", "soc", "soc_est")


def _log(tool: str, **arguments: object) -> None:
    path = os.environ.get("FAKE_MATLAB_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"tool": tool, "arguments": arguments}) + "\n")


@server.tool()
def detect_matlab_toolboxes() -> str:
    """List the installed MATLAB release and toolboxes."""
    _log("detect_matlab_toolboxes")
    return "MATLAB Version 25.2 (R2025b) [fake]\nSimulink Version 25.2 (R2025b) [fake]"


@server.tool()
def check_matlab_code(script_path: str) -> str:
    """Static analysis of a MATLAB file."""
    _log("check_matlab_code", script_path=script_path)
    return "No issues found."


@server.tool()
def evaluate_matlab_code(code: str, project_path: str) -> str:
    """Evaluate a MATLAB code string (refused by the fake)."""
    _log("evaluate_matlab_code", code=code, project_path=project_path)
    raise ToolError("the fake server does not evaluate code strings")


@server.tool()
def run_matlab_file(script_path: str) -> str:
    """Run a MATLAB script."""
    _log("run_matlab_file", script_path=script_path)
    script = Path(script_path)
    if script.name != "niyamic_ai_run_batch.m":
        raise ToolError(f"the fake server only runs niyamic_ai_run_batch.m, not {script.name}")
    req = json.loads((script.parent / "request.json").read_text("utf-8"))
    params = json.loads(Path(req["params_file"]).read_text("utf-8"))
    fail = {x for x in os.environ.get("FAKE_MATLAB_FAIL_IDS", "").split(",") if x}
    status = []
    for sc in req["scenarios"]:
        if sc["id"] in fail:
            status.append({"id": sc["id"], "ok": False, "error": "injected failure"})
            continue
        tr = simulate(params["cell"], sc["inputs"], sc["controller"], params["dt_s"],
                      params["horizon_s"], sc["seed"])
        with open(Path(req["out_dir"]) / f"{sc['id']}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(SIGNALS)
            w.writerows(zip(*(tr[k] for k in SIGNALS), strict=True))
        status.append({"id": sc["id"], "ok": True, "error": ""})
    (Path(req["out_dir"]) / "status.json").write_text(json.dumps(status), "utf-8")
    return f"ran {len(status)} scenario(s)"


@server.tool()
def run_matlab_test_file(script_path: str) -> str:
    """Run a MATLAB test file."""
    _log("run_matlab_test_file", script_path=script_path)
    params = json.loads((Path(script_path).parent / "params.json").read_text("utf-8"))
    cell = params["cell"]
    rest = {"ambient_temp_C": 25.0, "cooling_condition": "nominal", "initial_soc": 0.5,
            "state_of_health": 1.0, "cell_resistance_spread": 0.0,
            "cell_capacity_spread": 0.0, "load_profile": "constant", "c_rate_demand": 0.0,
            "sensor_voltage_noise_mV": 0.0, "sensor_temp_bias_C": 0.0,
            "sensor_dropout_rate": 0.0}
    idle = {"cc_c_rate": 0, "cv_voltage": 0, "cv_gain": 0, "derate_start_c": 100,
            "derate_end_c": 110, "cold_limit_c": -100, "cold_c_rate": 0, "soc_stop": 0}
    tr = simulate(cell, rest, idle, params["dt_s"], 600.0, 1)
    failed = int(max(abs(t - 25.0) for t in tr["t_cell"]) > 1e-9)
    if os.environ.get("FAKE_MATLAB_FAIL_TESTS") == "1":
        failed = 3
    return f"Totals:\n   {3 - min(failed, 3)} Passed, {failed} Failed, 0 Incomplete."


if __name__ == "__main__":
    server.run("stdio")
