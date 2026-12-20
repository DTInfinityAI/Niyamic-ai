# SPDX-License-Identifier: Apache-2.0
"""The generated MATLAB code, run in GNU Octave (skipped when Octave is not installed).

- Every ``.m`` template parses.
- The MATLAB ECM model (``niyamic_ai_ecm_simulate.m`` with its controller and load shape) matches
  the Python reference (``niyamic_ai/backends/matlab_mcp/ecm.py``) to machine precision on
  noise-free scenarios with both example controllers.

Simulink and Simscape are not available in Octave, so the Simscape plant is parsed only; its
gates (preflight, agreement) run on real MATLAB.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from niyamic_ai.backends.matlab_mcp.ecm import simulate

OCTAVE = shutil.which("octave-cli") or shutil.which("octave")
pytestmark = pytest.mark.skipif(OCTAVE is None, reason="GNU Octave is not installed")

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "niyamic_ai" / "envbuild" / "templates" / "matlab_ecm"
SHIM = ROOT / "tests" / "fakes" / "octave"
CELL = yaml.safe_load((ROOT / "examples" / "battery_bms" / "cell.yaml").read_text())["cell"]


def octave(script: str, cwd: Path) -> str:
    (cwd / "run.m").write_text(script)
    done = subprocess.run([OCTAVE, "--no-gui", "--quiet", "--no-init-file", "run.m"],
                          cwd=cwd, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def test_templates_parse(tmp_path):
    out = octave(f"""
files = dir('{TEMPLATES}/*.m');
for i = 1:numel(files)
  __parse_file__(fullfile(files(i).folder, files(i).name));
  printf('ok %s\\n', files(i).name);
end
""", tmp_path)
    assert out.count("ok ") == len(list(TEMPLATES.glob("*.m")))


BASE = dict(ambient_temp_C=25.0, cooling_condition="nominal", initial_soc=0.3,
            state_of_health=0.9, cell_resistance_spread=0.1, cell_capacity_spread=0.05,
            load_profile="constant", c_rate_demand=0.2, sensor_voltage_noise_mV=0.0,
            sensor_temp_bias_C=1.5, sensor_dropout_rate=0.0)
CASES = [BASE,
         {**BASE, "load_profile": "pulsed", "c_rate_demand": 0.35,
          "cooling_condition": "failed", "ambient_temp_C": 38.0},
         {**BASE, "load_profile": "dive_cycle", "ambient_temp_C": -8.0, "initial_soc": 0.75,
          "state_of_health": 0.7, "cooling_condition": "reduced"}]
CONTROLLERS = {
    "tuned": dict(cc_c_rate=0.7, cv_voltage=4.05, cv_gain=0.5, derate_start_c=35.0,
                  derate_end_c=45.0, cold_limit_c=10.0, cold_c_rate=0.08, soc_stop=0.95),
    "baseline": dict(cc_c_rate=1.0, cv_voltage=4.2, cv_gain=2.0, derate_start_c=50.0,
                     derate_end_c=60.0, cold_limit_c=-100.0, cold_c_rate=1.0, soc_stop=1.0),
}


def test_matlab_ecm_matches_python_reference(tmp_path):
    (tmp_path / "cases.json").write_text(json.dumps(
        {"cell": CELL, "cases": CASES, "ctrls": CONTROLLERS}))
    octave(f"""
addpath('{SHIM}'); addpath('{TEMPLATES}');
d = jsondecode(fileread('cases.json'));
names = fieldnames(d.ctrls); out = struct();
for c = 1:numel(names)
  for i = 1:numel(d.cases)
    out.(sprintf('%s_%d', names{{c}}, i)) = niyamic_ai_ecm_simulate(d.cell, d.cases(i), ...
        d.ctrls.(names{{c}}), 10, 7200, 1);
  end
end
fid = fopen('out.json', 'w'); fprintf(fid, '%s', jsonencode(out)); fclose(fid);
""", tmp_path)
    got = json.loads((tmp_path / "out.json").read_text())
    for name, ctrl in CONTROLLERS.items():
        for i, case in enumerate(CASES, 1):
            ref = simulate(CELL, case, ctrl, 10.0, 7200.0, 1)
            for signal, values in ref.items():
                diff = max(abs(a - b) for a, b in zip(values, got[f"{name}_{i}"][signal],
                                                      strict=True))
                assert diff < 1e-9, f"{name} case {i}: {signal} differs by {diff}"
