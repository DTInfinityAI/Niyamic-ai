# SPDX-License-Identifier: Apache-2.0
"""Bundled packs: schema-valid, rendered docs current, aliases resolve exactly."""
from __future__ import annotations

from pathlib import Path

import pytest

from niyamic_ai.odd.ontology import BUNDLED, load_ontology
from niyamic_ai.odd.resolve import Candidate, ExactResolver
from niyamic_ai.odd.shortlist import Shortlister
from niyamic_ai.odd.skill import write_skill

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("pack", BUNDLED)
def test_pack_valid_and_docs_current(pack):
    onto = load_ontology(pack)  # schema + structural validation on load
    assert len(onto.entries) > 0
    assert write_skill(onto, ROOT / "skills" / f"ontology-{pack}", check=True) == []


@pytest.mark.parametrize("phrase, entry", [
    ("water temperature", "ambient_temp_C"),
    ("cold soak", "ambient_temp_C"),
    ("fan failure", "cooling_condition"),
    ("SOH", "state_of_health"),
    ("capacity fade", "state_of_health"),
    ("dive cycle", "load_profile"),
    ("ADC noise", "sensor_voltage_noise_mV"),
    ("thermistor offset", "sensor_temp_bias_C"),
    ("stale measurements", "sensor_dropout_rate"),
])
def test_battery_aliases_resolve_exactly(phrase, entry):
    onto = load_ontology("battery")
    resolver = ExactResolver()
    resolver.bind(onto)
    cand = Candidate(name=phrase.replace(" ", "_"), phrase=phrase)
    res = resolver.resolve(cand, Shortlister(onto)(cand.query(), exact_keys=[phrase]), phrase)
    assert res.entry is not None and res.entry.name == entry and res.probability == 1.0


def test_unrelated_phrase_has_no_exact_match():
    onto = load_ontology("battery")
    resolver = ExactResolver()
    resolver.bind(onto)
    cand = Candidate(name="wind_speed", phrase="wind speed")
    res = resolver.resolve(cand, Shortlister(onto)(cand.query(), exact_keys=["wind speed"]), "")
    assert res.entry is None


def test_signals_never_resolve_as_parameters():
    onto = load_ontology("battery")
    assert "v_cell" not in onto and onto.signal("v_cell").unit == "V"
    assert all(not e.is_signal for e in onto.entries)
