# SPDX-License-Identifier: Apache-2.0
"""The Simscape Battery plant: every toolbox identifier it uses, as checked data.

The ``simscape_battery`` model builds a Simulink model around Simscape Battery's
*Battery Equivalent Circuit* cell block. The generated MATLAB code does not hard-code any
library path, block parameter, port or unit name: they all come from :data:`DEFAULT_NAMES`,
merged with the ``simscape_names`` environment option. Fixing a name for a given MATLAB
release is therefore a data change.

**Verification status.**

- *Confirmed against MathWorks documentation:* the cell block path
  ``batt_lib/Cells/Battery Equivalent Circuit``, and ``thermal_port = "model"``.
- *Unverified:* everything else here is the best available guess, not checked against an
  installed release. That includes the cell's parameter names, the foundation-library block
  paths, port ids and unit-parameter names.

Two gates in the generated model tests make that safe:

1. **Preflight** (``niyamic_ai_ssc_preflight.m``). Every block path must resolve and every
   parameter name must be one of the block's dialog parameters. Otherwise the tests fail and
   list the names the installed block does offer.
2. **Agreement.** On fixed noise-free scenarios, the Simscape plant must reproduce the tested
   ECM reference (``niyamic_ai_ecm_simulate.m``) within tolerance. This catches what preflight
   cannot: a wrong unit, current sign, port or table orientation.

The backend runs the model tests before any policy run, and a failure stops the
evaluation. So an unverified name can stop a run, but cannot change a verdict.

Names are validated before they reach MATLAB:

- block paths must start with an allowlisted library, so no user library with load
  callbacks can be pulled in;
- parameter, variable and unit names must be plain identifiers;
- option values must be plain words.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from niyamic_ai.envbuild.base import EnvironmentError

ALLOWED_LIBRARIES = ("batt_lib", "fl_lib", "nesl_utility", "simulink", "ee_lib")
_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,62}$")
_WORD = re.compile(r"^[A-Za-z0-9_.]{1,64}$")
_UNIT = re.compile(r"^[A-Za-z0-9_*/^.]{1,32}$")
_BLOCK = re.compile(r"^[A-Za-z0-9_]+(/[A-Za-z0-9_ ()-]+){1,6}$")
_PORT = re.compile(r"^(LConn|RConn|Inport|Outport)[1-9]$")

# Roles of the blocks the generated model uses.
BLOCK_ROLES = ("cell", "current_source", "electrical_reference", "voltage_sensor", "solver",
               "sl_to_ps", "ps_to_sl", "thermal_resistance", "temperature_source",
               "temperature_sensor", "thermal_reference", "constant", "outport")
# Quantities written into the cell block (value set from a model-workspace variable).
CELL_QUANTITIES = ("capacity", "soc_breakpoints", "temperature_breakpoints", "ocv", "r0", "r1",
                   "tau1", "thermal_mass")
PORT_ROLES = {
    "cell": ("pos", "neg", "thermal"),
    "current_source": ("input", "pos", "neg"),
    "electrical_reference": ("node",),
    "voltage_sensor": ("pos", "neg", "output"),
    "solver": ("node",),
    "sl_to_ps": ("input", "output"),
    "ps_to_sl": ("input", "output"),
    "thermal_resistance": ("a", "b"),
    "temperature_source": ("input", "a", "b"),
    "temperature_sensor": ("a", "b", "output"),
    "thermal_reference": ("node",),
    "constant": ("output",),
    "outport": ("input",),
}

DEFAULT_NAMES: dict[str, Any] = {
    "verified": {
        "blocks.cell": "MathWorks docs: CellModelBlock default block path",
        "cell_options.thermal_port": "MathWorks docs: CellModelBlock BlockParameters example",
    },
    "blocks": {
        "cell": "batt_lib/Cells/Battery Equivalent Circuit",
        "current_source": "fl_lib/Electrical/Electrical Sources/Controlled Current Source",
        "electrical_reference": "fl_lib/Electrical/Electrical Elements/Electrical Reference",
        "voltage_sensor": "fl_lib/Electrical/Electrical Sensors/Voltage Sensor",
        "solver": "nesl_utility/Solver Configuration",
        "sl_to_ps": "nesl_utility/Simulink-PS Converter",
        "ps_to_sl": "nesl_utility/PS-Simulink Converter",
        "thermal_resistance": "fl_lib/Thermal/Thermal Elements/Thermal Resistance",
        "temperature_source": "fl_lib/Thermal/Thermal Sources/Ideal Temperature Source",
        "temperature_sensor": "fl_lib/Thermal/Thermal Sensors/Ideal Temperature Sensor",
        "thermal_reference": "fl_lib/Thermal/Thermal Elements/Thermal Reference",
        "constant": "simulink/Sources/Constant",
        "outport": "simulink/Sinks/Out1",
    },
    # Block parameter names for each quantity, and their unit parameters.
    "cell_params": {
        "capacity": "AH",
        "soc_breakpoints": "SOC_vec",
        "temperature_breakpoints": "T_vec",
        "ocv": "V0_mat",
        "r0": "R0_mat",
        "r1": "R1_mat",
        "tau1": "tau1_mat",
        "thermal_mass": "thermal_mass",
    },
    "cell_units": {
        "AH_unit": "A*hr",
        "T_vec_unit": "K",
        "V0_mat_unit": "V",
        "R0_mat_unit": "Ohm",
        "R1_mat_unit": "Ohm",
        "tau1_mat_unit": "s",
        "thermal_mass_unit": "J/K",
    },
    # Plain option values set on the cell block.
    "cell_options": {"thermal_port": "model"},
    # Initial-condition targets: Simscape's <var>, <var>_specify, <var>_priority, <var>_unit.
    "cell_targets": {"initial_soc": "stateOfCharge"},
    # Tables are given as [SOC x T] (rows SOC) unless this says "T_by_SOC".
    "table_orientation": "SOC_by_T",
    "params": {
        "thermal_resistance": "resistance",
        "thermal_resistance_unit": "resistance_unit",
        "converter_unit": "Unit",
        "constant_value": "Value",
    },
    "ports": {
        "cell": {"pos": "LConn1", "neg": "RConn1", "thermal": "LConn2"},
        "current_source": {"input": "LConn1", "pos": "LConn2", "neg": "RConn1"},
        "electrical_reference": {"node": "LConn1"},
        "voltage_sensor": {"pos": "LConn1", "neg": "RConn2", "output": "RConn1"},
        "solver": {"node": "RConn1"},
        "sl_to_ps": {"input": "Inport1", "output": "RConn1"},
        "ps_to_sl": {"input": "LConn1", "output": "Outport1"},
        "thermal_resistance": {"a": "LConn1", "b": "RConn1"},
        "temperature_source": {"input": "LConn1", "a": "LConn2", "b": "RConn1"},
        "temperature_sensor": {"a": "LConn1", "b": "RConn2", "output": "RConn1"},
        "thermal_reference": {"node": "LConn1"},
        "constant": {"output": "Outport1"},
        "outport": {"input": "Inport1"},
    },
    # +1 if a positive source input charges the cell, -1 if it discharges it.
    "charge_sign": 1,
    # Temperature breakpoints for the R0(T) table, in degC (Arrhenius from the cell data).
    "temperature_grid_c": [-30.0, -20.0, -10.0, 0.0, 10.0, 25.0, 40.0, 60.0],
    # Agreement gate: largest allowed difference from the ECM reference.
    "agreement": {"v_tol": 0.03, "t_tol": 1.0},
}


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) \
            else copy.deepcopy(v)
    return out


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise EnvironmentError(f"simscape_names: {message}")


def check_names(over: dict[str, Any] | None = None) -> dict[str, Any]:
    """The defaults merged with ``over``, validated as data. Raises EnvironmentError."""
    if over is not None and not isinstance(over, dict):
        raise EnvironmentError("simscape_names must be a mapping")
    names = _merge(DEFAULT_NAMES, over or {})
    unknown = sorted(set(names) - set(DEFAULT_NAMES))
    _need(not unknown, f"unknown keys {unknown}")
    blocks = names["blocks"]
    _need(set(blocks) == set(BLOCK_ROLES), f"blocks must name exactly {list(BLOCK_ROLES)}")
    for role, path in blocks.items():
        _need(isinstance(path, str) and bool(_BLOCK.match(path))
              and path.split("/")[0] in ALLOWED_LIBRARIES,
              f"blocks.{role} must be a block path in {list(ALLOWED_LIBRARIES)}")
    params = names["cell_params"]
    _need(set(params) == set(CELL_QUANTITIES),
          f"cell_params must name exactly {list(CELL_QUANTITIES)}")
    for group in ("cell_params", "params", "cell_targets"):
        for key, value in names[group].items():
            _need(isinstance(value, str) and bool(_IDENT.match(value)),
                  f"{group}.{key} must be an identifier")
    _need(set(names["params"]) == set(DEFAULT_NAMES["params"]),
          f"params must name exactly {sorted(DEFAULT_NAMES['params'])}")
    _need(set(names["cell_targets"]) == {"initial_soc"}, "cell_targets must name initial_soc")
    for key, value in names["cell_units"].items():
        _need(bool(_IDENT.match(key)) and isinstance(value, str) and bool(_UNIT.match(value)),
              f"cell_units.{key} must map an identifier to a unit")
    for key, value in names["cell_options"].items():
        _need(bool(_IDENT.match(key)) and isinstance(value, str) and bool(_WORD.match(value)),
              f"cell_options.{key} must map an identifier to a plain word")
    _need(names["table_orientation"] in ("SOC_by_T", "T_by_SOC"),
          "table_orientation must be SOC_by_T or T_by_SOC")
    ports = names["ports"]
    _need(set(ports) == set(PORT_ROLES), f"ports must cover {list(PORT_ROLES)}")
    for role, wanted in PORT_ROLES.items():
        _need(isinstance(ports[role], dict) and set(ports[role]) == set(wanted),
              f"ports.{role} must name {list(wanted)}")
        for key, value in ports[role].items():
            _need(isinstance(value, str) and bool(_PORT.match(value)),
                  f"ports.{role}.{key} must look like LConn1, RConn1, Inport1 or Outport1")
    _need(names["charge_sign"] in (1, -1), "charge_sign must be 1 or -1")
    grid = names["temperature_grid_c"]
    _need(isinstance(grid, list) and 2 <= len(grid) <= 20
          and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in grid)
          and all(b > a for a, b in zip(grid, grid[1:], strict=False))
          and -60 <= grid[0] and grid[-1] <= 120,
          "temperature_grid_c must be 2-20 increasing temperatures in [-60, 120]")
    agree = names["agreement"]
    _need(isinstance(agree, dict) and set(agree) == {"v_tol", "t_tol"}
          and all(isinstance(agree[k], (int, float)) and 0 < agree[k] <= 1.0 for k in agree)
          and agree["t_tol"] <= 5.0, "agreement tolerances must be in (0, 1] V and (0, 5] K")
    _need(isinstance(names["verified"], dict)
          and all(isinstance(k, str) and isinstance(v, str) and len(v) <= 200
                  for k, v in names["verified"].items()), "verified must map names to notes")
    names["temperature_grid_c"] = [float(x) for x in grid]
    names["agreement"] = {k: float(v) for k, v in agree.items()}
    return names
