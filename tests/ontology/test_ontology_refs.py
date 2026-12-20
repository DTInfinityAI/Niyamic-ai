# SPDX-License-Identifier: Apache-2.0
"""ODD parameters that point into an ontology (ontology_ref), signal leaves, the battery pack."""
from pathlib import Path

import pytest
import yaml

from niyamic_ai.cli import main
from niyamic_ai.odd import check_odd, load_odd
from niyamic_ai.odd.levels import level_options
from niyamic_ai.odd.ontology import Ontology, OntologyError, load_ontology
from niyamic_ai.odd.shortlist import Shortlister
from niyamic_ai.odd.skill import write_skill

ROOT = Path(__file__).resolve().parents[2]


def param(**kw):
    base = {"name": "ambient", "category": "environment", "type": "continuous",
            "unit": "degC", "range": [-10, 40], "ontology_ref": "ambient_temp_C"}
    return {**base, **kw}


def odd(*params, ontology="battery"):
    doc = {"name": "bms", "version": "1", "parameters": list(params)}
    if ontology:
        doc["ontology"] = ontology
    return doc


def test_battery_pack_loads_and_is_valid():
    onto = load_ontology("battery")
    assert onto.check() == ([], [])
    assert {e.name for e in onto.entries} >= {
        "ambient_temp_C", "initial_soc", "state_of_health", "load_profile", "c_rate_demand",
        "cell_resistance_spread", "cell_capacity_spread", "sensor_voltage_noise_mV",
        "sensor_temp_bias_C", "sensor_dropout_rate", "cooling_condition"}
    assert {s.name for s in onto.signals} >= {"v_cell", "t_cell", "soc_est", "i_cell"}
    for e in onto.entries:
        assert e.grounding.get("matlab_ecm"), f"{e.name} has no matlab_ecm grounding"
    assert onto["initial_soc"].runtime_signal == "soc_est"


def test_signals_are_not_parameters():
    onto = load_ontology("battery")
    assert "v_cell" not in onto and onto.signal("v_cell").unit == "V"
    with pytest.raises(KeyError):
        onto["v_cell"]
    sl = Shortlister(onto, k=40)
    assert all(not s.entry.is_signal for s in sl("cell voltage"))
    assert "v_cell" not in level_options(onto, "battery_signals")


def test_runtime_signal_must_exist():
    with pytest.raises(OntologyError, match="runtime_signal"):
        Ontology.from_dict({"name": "x", "version": "1", "nodes": [
            {"id": "sensors"},
            {"id": "noise", "parent": "sensors", "type": "continuous", "range": [0, 1],
             "runtime_signal": "nope"}]})


def test_ontology_ref_checks():
    assert check_odd(odd(param())).ok
    cases = [
        (param(range=[-40, 40]), "outside ambient_temp_C's allowed range [-30, 60]"),
        (param(unit="K"), "unit 'K' does not match"),
        (param(ontology_ref="nope"), "is not an entry of battery@0.1.0"),
        (param(ontology_ref="v_cell"), "is a runtime signal, not a parameter"),
        (param(name="profile", category="task", type="categorical", unit=None, range=None,
               values=["constant", "sprint"], ontology_ref="load_profile"),
         "values ['sprint'] are not allowed by load_profile"),
        (param(type="boolean", unit=None, range=None), "does not match ambient_temp_C"),
    ]
    for p, message in cases:
        p = {k: v for k, v in p.items() if v is not None}
        report = check_odd(odd(p))
        assert not report.ok and any(message in e for e in report.errors), report.errors
    report = check_odd(odd(param(), ontology=None))
    assert report.errors == ["parameters use ontology_ref, but the document names no 'ontology'"]
    report = check_odd(odd(param(), ontology="missing.yaml"))
    assert report.errors[0].startswith("ontology: no ontology file")


def test_ontology_path_resolves_relative_to_the_odd(tmp_path, capsys):
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / "bat.yaml").write_text(
        yaml.safe_dump(load_ontology("battery").to_dict()))
    (tmp_path / "odds").mkdir()
    path = tmp_path / "odds" / "odd.yaml"
    path.write_text(yaml.safe_dump(odd(param(), ontology="../packs/bat.yaml")))
    assert load_odd(path)["ambient"].ontology_ref == "ambient_temp_C"
    assert main(["validate", str(path)]) == 0
    path.write_text(yaml.safe_dump(odd(param(range=[-50, 0]), ontology="../packs/bat.yaml")))
    assert main(["validate", str(path)]) == 2
    assert "allowed range" in capsys.readouterr().out


def test_grounding_takes_backend_keys():
    p = param(grounding={"sim": "t_amb", "matlab_ecm": "ambient_temp_C"})
    assert check_odd(odd(p)).ok


def test_bundled_battery_skill_is_up_to_date():
    assert write_skill(load_ontology("battery"), ROOT / "skills" / "ontology-battery",
                       check=True) == []
