# SPDX-License-Identifier: Apache-2.0
"""The policy under test: settings of a CC-CV charge controller that runs inside the model.

The controller itself is the generated MATLAB code (``charge_controller`` in
``niyamic_ai_ecm_simulate.m``). It runs on the BMS's measurements, not the true cell state:

- constant current at ``cc_c_rate`` x capacity until the estimated SOC reaches ``soc_stop``;
- a constant-voltage loop towards ``cv_voltage`` with integral gain ``cv_gain``;
- linear derating from full current at ``derate_start_c`` to none at ``derate_end_c``;
- at or below ``cold_limit_c`` the current is capped at ``cold_c_rate`` x capacity.

A policy object for the ``matlab_mcp`` backend supplies these numbers through
``matlab_params()``. Swap this file for your own controller's parameters.
"""
from __future__ import annotations


class ChargeController:
    def __init__(self, cc_c_rate: float, cv_voltage: float, cv_gain: float,
                 derate_start_c: float, derate_end_c: float, cold_limit_c: float,
                 cold_c_rate: float, soc_stop: float) -> None:
        self.settings = {
            "cc_c_rate": cc_c_rate, "cv_voltage": cv_voltage, "cv_gain": cv_gain,
            "derate_start_c": derate_start_c, "derate_end_c": derate_end_c,
            "cold_limit_c": cold_limit_c, "cold_c_rate": cold_c_rate, "soc_stop": soc_stop,
        }

    def matlab_params(self) -> dict[str, float]:
        return dict(self.settings)


# The first tuning: aggressive CV gain at the cell's absolute limit, no cold-charge limit.
BASELINE = dict(cc_c_rate=1.0, cv_voltage=4.2, cv_gain=2.0, derate_start_c=50.0,
                derate_end_c=60.0, cold_limit_c=-100.0, cold_c_rate=1.0, soc_stop=1.0)

# Retuned: CV setpoint with margin for sensor noise, gentler loop, derating well below the
# thermal limit, and a cold-charge limit that allows for the temperature sensor's bias.
TUNED = dict(cc_c_rate=0.7, cv_voltage=4.05, cv_gain=0.5, derate_start_c=35.0,
             derate_end_c=45.0, cold_limit_c=10.0, cold_c_rate=0.08, soc_stop=0.95)


def baseline() -> ChargeController:
    return ChargeController(**BASELINE)


def tuned() -> ChargeController:
    return ChargeController(**TUNED)
