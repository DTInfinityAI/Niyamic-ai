# SPDX-License-Identifier: Apache-2.0
"""Python reference of the MATLAB battery model and charge controller.

This mirrors ``niyamic_ai/envbuild/templates/matlab_ecm/niyamic_ai_ecm_simulate.m`` (and its
``niyamic_ai_bms_controller.m`` and ``niyamic_ai_load_shape.m``) line for line.
The mock MATLAB MCP server in the test suite runs it, so CI exercises the whole backend
without MATLAB. Noise comes from NumPy here and from MATLAB's generator there, so the two
agree statistically, not sample for sample.

Model: first-order Thevenin equivalent circuit plus a lumped thermal node (see
:mod:`niyamic_ai.envbuild.matlab_ecm`). ``I`` is the net cell current, positive when
discharging: the vehicle's load draws ``I_load`` while the charger, run by the controller
under test, pushes ``I_chg``, so ``I = I_load - I_chg``.

The BMS sees measurements, not the truth: voltage with Gaussian noise, temperature with a
constant bias, and both held at their last value when a sample drops out. It estimates SOC
by coulomb counting against the *nominal* capacity, so an aged cell's estimate drifts high.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

CONTROLLER_KEYS = ("cc_c_rate", "cv_voltage", "cv_gain", "derate_start_c", "derate_end_c",
                   "cold_limit_c", "cold_c_rate", "soc_stop")


def load_shape(profile: str, t: float) -> float:
    """Load current as a multiple of its mean (each profile averages 1)."""
    if profile == "constant":
        return 1.0
    if profile == "pulsed":  # 30 s at 2.5x, 90 s at 0.5x
        return 2.5 if (t % 120.0) < 30.0 else 0.5
    if profile == "dive_cycle":  # stepped 30-minute cycle: descend, work, ascend
        phase = t % 1800.0
        return 0.5 if phase < 600.0 else (1.5 if phase < 1200.0 else 1.0)
    raise ValueError(f"unknown load profile {profile!r}")


def controller(ctrl: dict[str, float], q_nom: float, v_meas: float, t_meas: float,
               soc_est: float, i_prev: float) -> float:
    """CC-CV charge current with temperature derating and a cold-charge limit."""
    target = 0.0 if soc_est >= ctrl["soc_stop"] else ctrl["cc_c_rate"] * q_nom
    if t_meas >= ctrl["derate_end_c"]:
        target = 0.0
    elif t_meas > ctrl["derate_start_c"]:
        span = ctrl["derate_end_c"] - ctrl["derate_start_c"]
        target *= (ctrl["derate_end_c"] - t_meas) / span
    if t_meas <= ctrl["cold_limit_c"]:
        target = min(target, ctrl["cold_c_rate"] * q_nom)
    i_cv = i_prev + ctrl["cv_gain"] * q_nom * (ctrl["cv_voltage"] - v_meas)
    return max(0.0, min(target, i_cv))


def simulate(cell: dict[str, Any], scenario: dict[str, Any], ctrl: dict[str, float],
             dt: float, horizon: float, seed: int) -> dict[str, list[float]]:
    """Simulate one scenario; ``scenario`` is keyed by the model's input names."""
    rng = np.random.default_rng(seed)
    q_nom = cell["q_nom_ah"]
    soh = scenario["state_of_health"]
    q_eff = q_nom * soh * (1.0 - scenario["cell_capacity_spread"])
    r1, c1 = cell["r1_ohm"], cell["c1_f"]
    tau = r1 * c1
    cooling = {"nominal": 1.0, "reduced": cell["cooling_factor_reduced"],
               "failed": cell["cooling_factor_failed"]}[scenario["cooling_condition"]]
    r_th = cell["r_th_k_per_w"] * cooling
    t_amb = scenario["ambient_temp_C"]
    t_ref_k = cell["t_ref_c"] + 273.15
    ocv_soc, ocv_v = np.asarray(cell["ocv_soc"]), np.asarray(cell["ocv_v"])
    i_load_mean = scenario["c_rate_demand"] * q_nom
    noise = scenario["sensor_voltage_noise_mV"] / 1000.0
    bias = scenario["sensor_temp_bias_C"]
    dropout = scenario["sensor_dropout_rate"]
    profile = scenario["load_profile"]

    soc = soc_est = scenario["initial_soc"]
    v1, temp, i_chg, i_net = 0.0, t_amb, 0.0, 0.0
    v_meas = t_meas = None
    n = int(round(horizon / dt)) + 1
    out: dict[str, list[float]] = {k: [] for k in ("time", "v_cell", "t_cell", "i_cell",
                                                   "i_charge", "soc", "soc_est")}
    for k in range(n):
        t = k * dt
        r0 = (cell["r0_ref_ohm"] * math.exp(cell["ea_over_r_k"] * (1.0 / (temp + 273.15)
                                                                   - 1.0 / t_ref_k))
              * (1.0 + scenario["cell_resistance_spread"]) / soh)
        ocv = float(np.interp(min(max(soc, 0.0), 1.0), ocv_soc, ocv_v))
        # The BMS measures the terminal voltage under the current it last commanded.
        v_now = ocv - i_net * r0 - v1
        drop, n_v = rng.random(), rng.standard_normal()
        if v_meas is None or drop >= dropout:
            v_meas, t_meas = v_now + noise * n_v, temp + bias
        i_chg = controller(ctrl, q_nom, v_meas, t_meas, soc_est, i_chg)
        i_net = i_load_mean * load_shape(profile, t) - i_chg
        v = ocv - i_net * r0 - v1
        out["time"].append(t)
        out["v_cell"].append(v)
        out["t_cell"].append(temp)
        out["i_cell"].append(i_net)
        out["i_charge"].append(max(0.0, -i_net))
        out["soc"].append(soc)
        out["soc_est"].append(soc_est)
        # Advance the state one step.
        decay = math.exp(-dt / tau)
        v1_prev = v1
        v1 = v1 * decay + r1 * (1.0 - decay) * i_net
        # Joule heat: I^2 R0 in the series resistance, V1^2 / R1 in the RC branch (V1
        # averaged over the step).
        v1_mid = (v1_prev + v1) / 2.0
        heat = i_net * i_net * r0 + v1_mid * v1_mid / r1 - (temp - t_amb) / r_th
        temp += dt * heat / cell["c_th_j_per_k"]
        soc -= cell["eta"] * i_net * dt / (3600.0 * q_eff)
        soc_est -= i_net * dt / (3600.0 * q_nom)
    return out
