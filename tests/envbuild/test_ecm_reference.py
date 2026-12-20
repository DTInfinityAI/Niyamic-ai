# SPDX-License-Identifier: Apache-2.0
"""The Python reference model, which the fake MATLAB server runs (and mirrors the .m file)."""
from __future__ import annotations

from pathlib import Path

import yaml

from niyamic_ai.backends.matlab_mcp.ecm import controller, load_shape, simulate

BATTERY = Path(__file__).resolve().parents[2] / "examples" / "battery_bms"

CELL = yaml.safe_load((BATTERY / "cell.yaml").read_text())["cell"]
REST = {"ambient_temp_C": 25.0, "cooling_condition": "nominal", "initial_soc": 0.5,
        "state_of_health": 1.0, "cell_resistance_spread": 0.0, "cell_capacity_spread": 0.0,
        "load_profile": "constant", "c_rate_demand": 0.0, "sensor_voltage_noise_mV": 0.0,
        "sensor_temp_bias_C": 0.0, "sensor_dropout_rate": 0.0}
IDLE = {"cc_c_rate": 0, "cv_voltage": 0, "cv_gain": 0, "derate_start_c": 100,
        "derate_end_c": 110, "cold_limit_c": -100, "cold_c_rate": 0, "soc_stop": 0}


def test_rest_is_steady():
    tr = simulate(CELL, REST, IDLE, 10.0, 600.0, 1)
    assert len(tr["time"]) == 61
    assert max(tr["v_cell"]) - min(tr["v_cell"]) < 1e-12
    assert abs(tr["v_cell"][0] - 3.74) < 1e-12
    assert all(abs(t - 25.0) < 1e-12 for t in tr["t_cell"])


def test_charge_balance():
    s = {**REST, "c_rate_demand": 0.5}
    tr = simulate(CELL, s, IDLE, 10.0, 1800.0, 1)
    removed = sum(tr["i_cell"][:-1]) * 10.0 / 3600.0
    assert abs((tr["soc"][0] - tr["soc"][-1]) * CELL["q_nom_ah"] - CELL["eta"] * removed) < 1e-9


def test_load_profiles_average_one():
    for profile in ("constant", "pulsed", "dive_cycle"):
        mean = sum(load_shape(profile, t) for t in range(0, 3600)) / 3600
        assert abs(mean - 1.0) < 1e-9


def test_controller_limits():
    ctrl = {"cc_c_rate": 1.0, "cv_voltage": 4.1, "cv_gain": 1.0, "derate_start_c": 40,
            "derate_end_c": 50, "cold_limit_c": 5, "cold_c_rate": 0.1, "soc_stop": 0.9}
    assert controller(ctrl, 5.0, 3.7, 25.0, 0.5, 10.0) == 5.0       # CC
    assert controller(ctrl, 5.0, 3.7, 45.0, 0.5, 10.0) == 2.5       # half derated
    assert controller(ctrl, 5.0, 3.7, 55.0, 0.5, 10.0) == 0.0       # too hot
    assert controller(ctrl, 5.0, 3.7, 0.0, 0.5, 10.0) == 0.5        # cold cap
    assert controller(ctrl, 5.0, 3.7, 25.0, 0.95, 10.0) == 0.0      # full
    assert controller(ctrl, 5.0, 4.2, 25.0, 0.5, 0.0) == 0.0        # CV pulls to zero
