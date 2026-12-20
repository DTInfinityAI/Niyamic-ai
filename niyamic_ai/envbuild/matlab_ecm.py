# SPDX-License-Identifier: Apache-2.0
"""Builder for the MATLAB battery model run through the MATLAB MCP server.

The default model is a first-order Thevenin equivalent circuit with a lumped thermal node.
It needs no MATLAB toolboxes:

- SOC: ``dSOC/dt = -eta * I / (3600 * Q_eff)``, with ``Q_eff = Q_nom * SOH * (1 - capacity spread)``
- RC branch: ``dV1/dt = -V1 / (R1 * C1) + I / C1``
- terminal voltage: ``V = OCV(SOC) - I * R0 - V1``
- thermal: ``C_th * dT/dt = I^2 * R0 + V1^2 / R1 - (T - T_amb) / R_th``
- ``R0 = R0_ref * f(T) * (1 + resistance spread) / SOH`` with Arrhenius ``f(T)``

``I`` is the net cell current, positive when discharging. The policy under test is a
CC-CV charge controller with temperature derating, run inside the model on the BMS's
measurements; the policy object supplies its settings (``matlab_params()``).

Every cell constant comes from the ``cell`` option (the example ships them in
``examples/battery_bms/cell.yaml``); none is hard-coded. They are PLACEHOLDERS until
confirmed against the cell datasheet or test data.
"""
from __future__ import annotations

import math
from typing import Any

from niyamic_ai.envbuild.base import EnvironmentBuilder, EnvironmentError
from niyamic_ai.odd.model import ODD
from niyamic_ai.odd.ontology import Ontology

GROUNDING_KEY = "matlab_ecm"

# The scenario inputs the model reads, by grounding name.
NUMERIC_INPUTS = ("ambient_temp_C", "initial_soc", "state_of_health", "cell_resistance_spread",
                  "cell_capacity_spread", "c_rate_demand", "sensor_voltage_noise_mV",
                  "sensor_temp_bias_C", "sensor_dropout_rate")
CATEGORICAL_INPUTS = {"load_profile": ("constant", "pulsed", "dive_cycle"),
                      "cooling_condition": ("nominal", "reduced", "failed")}
MODEL_INPUTS = (*NUMERIC_INPUTS, *CATEGORICAL_INPUTS)

SIGNALS = ("v_cell", "t_cell", "i_cell", "i_charge", "soc", "soc_est")

CELL_SCALARS = ("q_nom_ah", "r0_ref_ohm", "r1_ohm", "c1_f", "c_th_j_per_k", "r_th_k_per_w",
                "eta", "ea_over_r_k", "t_ref_c", "cooling_factor_reduced",
                "cooling_factor_failed")
CELL_TABLES = ("ocv_soc", "ocv_v")

MODELS = ("ecm_thevenin", "simscape_battery")


def odd_grounding(odd: ODD, ontology: Ontology | None) -> dict[str, str]:
    """``{ODD parameter: model input name}`` from grounding, else the ontology entry's."""
    out: dict[str, str] = {}
    for p in odd.parameters:
        name = p.grounding.get(GROUNDING_KEY)
        if not name and p.ontology_ref and ontology is not None and p.ontology_ref in ontology:
            name = ontology[p.ontology_ref].grounding.get(GROUNDING_KEY)
        if name:
            out[p.name] = name
    return out


def check_cell(cell: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in (*CELL_SCALARS, *CELL_TABLES) if k not in cell]
    if missing:
        raise EnvironmentError(
            "cell parameters missing: " + ", ".join(missing)
            + " (set them in the environment's cell options; values are placeholders until "
              "confirmed against the datasheet)")
    unknown = sorted(set(cell) - set(CELL_SCALARS) - set(CELL_TABLES))
    if unknown:
        raise EnvironmentError(f"unknown cell parameters: {', '.join(unknown)}")
    out: dict[str, Any] = {}
    for k in CELL_SCALARS:
        v = cell[k]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            raise EnvironmentError(f"cell.{k} must be a number")
        out[k] = float(v)
    for k in ("q_nom_ah", "r0_ref_ohm", "r1_ohm", "c1_f", "c_th_j_per_k", "r_th_k_per_w",
              "cooling_factor_reduced", "cooling_factor_failed"):
        if out[k] <= 0:
            raise EnvironmentError(f"cell.{k} must be positive")
    if not 0 < out["eta"] <= 1:
        raise EnvironmentError("cell.eta must be in (0, 1]")
    soc, volts = cell["ocv_soc"], cell["ocv_v"]
    if not (isinstance(soc, list) and isinstance(volts, list) and len(soc) == len(volts) >= 2):
        raise EnvironmentError("cell.ocv_soc and cell.ocv_v must be equal-length lists")
    soc = [float(x) for x in soc]
    if any(b <= a for a, b in zip(soc, soc[1:], strict=False)) or soc[0] > 0 or soc[-1] < 1:
        raise EnvironmentError("cell.ocv_soc must increase strictly and span [0, 1]")
    out["ocv_soc"], out["ocv_v"] = soc, [float(v) for v in volts]
    return out


MODEL_TESTS = {"ecm_thevenin": "test_niyamic_ai_ecm.m", "simscape_battery": "test_niyamic_ai_ssc.m"}


class MatlabECMBuilder(EnvironmentBuilder):
    """MATLAB battery models for the ``matlab_mcp`` backend.

    ``model: ecm_thevenin`` (the default, ``auto``) is the self-contained Thevenin model.
    ``model: simscape_battery`` puts Simscape Battery's cell block in the same loop with the
    same controller (see :mod:`niyamic_ai.envbuild.simscape` for how its toolbox names are checked).
    Every bundle carries both models' templates, so a worker validates one fixed file set.
    """

    name = "matlab_ecm"
    backend = "matlab_mcp"
    template_version = "2"

    def template_files(self) -> list[str]:
        return ["niyamic_ai_ecm_batch.m", "niyamic_ai_ecm_simulate.m", "niyamic_ai_run_batch.m",
                "niyamic_ai_bms_controller.m", "niyamic_ai_load_shape.m", "test_niyamic_ai_ecm.m",
                "niyamic_ai_ssc_build.m", "niyamic_ai_ssc_simulate.m", "niyamic_ai_ssc_preflight.m",
                "niyamic_ai_ssc_variables.m", "test_niyamic_ai_ssc.m"]

    def params(self, odd: ODD, ontology: Ontology | None,
               options: dict[str, Any]) -> dict[str, Any]:
        from niyamic_ai.envbuild.simscape import check_names

        model = options.get("model", "auto")
        if model == "auto":
            model = "ecm_thevenin"
        if model not in MODEL_TESTS:
            raise EnvironmentError(f"unknown model {model!r} (use auto, ecm_thevenin or "
                                   "simscape_battery)")
        if model != "simscape_battery" and options.get("simscape_names") is not None:
            raise EnvironmentError("simscape_names applies to model: simscape_battery only")
        grounding = odd_grounding(odd, ontology)
        unknown = sorted({v for v in grounding.values()} - set(MODEL_INPUTS))
        if unknown:
            raise EnvironmentError(f"the model has no inputs named {unknown}; it reads "
                                   f"{', '.join(MODEL_INPUTS)}")
        missing = sorted(set(MODEL_INPUTS) - set(grounding.values()))
        if missing:
            raise EnvironmentError(
                "the ODD does not ground these model inputs (grounding.matlab_ecm or an "
                f"ontology_ref): {', '.join(missing)}")
        for p in odd.parameters:
            name = grounding.get(p.name)
            if name in CATEGORICAL_INPUTS:
                bad = [v for v in p.domain if v not in CATEGORICAL_INPUTS[name]]
                if p.type != "categorical" or bad:
                    raise EnvironmentError(f"{p.name}: the model's {name} takes "
                                           f"{list(CATEGORICAL_INPUTS[name])}")
            elif name in NUMERIC_INPUTS and not p.is_numeric:
                raise EnvironmentError(f"{p.name}: the model's {name} is numeric")
        note = ("Cell constants are placeholders until confirmed against datasheet or test "
                "data. A verdict on this model says nothing about a real pack until the model "
                "is calibrated.")
        out = {
            "model": model,
            "model_tests": MODEL_TESTS[model],
            "cell": check_cell(dict(options.get("cell") or {})),
            "dt_s": float(options.get("dt_s", 10.0)),
            "horizon_s": float(options.get("horizon_s", 7200.0)),
            "inputs": grounding,
            "signals": list(SIGNALS),
            "note": note,
        }
        if model == "simscape_battery":
            out["simscape"] = check_names(options.get("simscape_names"))
            out["note"] = note + (
                " The Simscape Battery plant's toolbox names are unverified until its model "
                "tests (preflight and agreement with the reference model) pass on your "
                "MATLAB release.")
        return out
