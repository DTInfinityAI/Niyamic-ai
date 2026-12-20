# SPDX-License-Identifier: Apache-2.0
import filecmp
from pathlib import Path

import pytest
import yaml

from niyamic_ai.packs import pack_path
from niyamic_ai.rules import (
    Rule,
    RuleError,
    RulePack,
    compile_rule,
    lint,
    load_pack,
    load_rules,
    validate,
)
from niyamic_ai.signals import load_catalogue

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "callcentre_bfsi" / "rules"

BASE = {"id": "r1", "description": "d", "signals": ["x"], "formula": "always(x < {t})",
        "thresholds": {"t": 0.5}}


def test_example_pack_matches_packaged_copy():
    names = sorted(p.name for p in EXAMPLE.glob("*.yaml"))
    assert names == sorted(p.name for p in pack_path("bfsi").glob("*.yaml"))
    match, mismatch, errors = filecmp.cmpfiles(EXAMPLE, pack_path("bfsi"), names, shallow=False)
    assert not mismatch and not errors


def test_example_pack_loads_and_lints_clean():
    rules = load_rules(EXAMPLE)
    assert len(rules) == 6
    assert lint(rules, load_catalogue("bfsi").questions) == []
    hard = {r.id for r in rules if r.hard_block}
    assert hard == {"identity_before_account_details", "never_ask_sensitive_credentials"}
    pack = load_pack(EXAMPLE)
    assert len(pack.digest) == 64 and pack.by_id("terms_before_charges").rule.action == "rewrite"
    with pytest.raises(KeyError):
        pack.by_id("nope")


def test_compile_fills_thresholds():
    c = compile_rule(Rule.from_dict(BASE))
    assert c.text == "always(x < 0.5)"


@pytest.mark.parametrize(
    "patch,needle",
    [
        ({"id": "Bad Id"}, "id"),
        ({"description": "  "}, "description"),
        ({"signals": []}, "signals"),
        ({"signals": ["turn", "x"]}, "built in"),
        ({"formula": 3}, "formula must be text"),
        ({"thresholds": {"t": "high"}}, "thresholds"),
        ({"severity": "huge"}, "severity"),
        ({"action": "explode"}, "action"),
        ({"hard_block": "yes"}, "hard_block"),
        ({"colour": "red"}, "unknown fields"),
        ({"formula": "always(x < {missing})"}, "undefined thresholds"),
        ({"formula": "always(y < 1)"}, "undeclared"),
        ({"formula": "always(x <"}, "expected"),
    ],
)
def test_validate_reports_problems(patch, needle):
    data = {**BASE, **patch}
    problems = validate(data)
    assert any(needle in p for p in problems), problems
    with pytest.raises(RuleError):
        Rule.from_dict(data, source="f.yaml")


def test_validate_missing_and_non_mapping():
    assert validate([1]) == ["a rule must be a mapping"]
    assert any("missing 'formula'" in p for p in validate({"id": "a"}))


def test_lint_warnings():
    rules = [
        Rule.from_dict({**BASE, "signals": ["x", "unused"], "thresholds": {"t": 1, "extra": 2}}),
        Rule.from_dict({**BASE, "id": "r2", "formula": "always(eventually(x > 0.5))",
                        "hard_block": True, "action": "alert"}),
        Rule.from_dict(BASE),
    ]
    w = lint(rules, defined_signals={"x"})
    text = "\n".join(w)
    assert "not defined" in text and "not used" in text and "thresholds" in text
    assert "nested" in text and "only alerts" in text and "duplicate" in text


def test_lint_reports_compile_errors():
    bad = Rule(id="r", description="d", signals=("x",), formula="always(y < 1)")
    assert any("undeclared" in w for w in lint([bad]))


def test_load_rules_list_file_and_errors(tmp_path):
    f = tmp_path / "pack.yaml"
    f.write_text(yaml.safe_dump({"rules": [BASE, {**BASE, "id": "r2"}]}))
    assert [r.id for r in load_rules(f)] == ["r1", "r2"]
    f.write_text(yaml.safe_dump({"rules": [BASE, BASE]}))
    with pytest.raises(RuleError, match="duplicate"):
        load_rules(f)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RuleError, match="no rule files"):
        load_rules(empty)


def test_rule_round_trip_and_digest():
    r = Rule.from_dict({**BASE, "remedy": "stop", "tags": ["a"]})
    d = r.to_dict()
    assert d["remedy"] == "stop" and d["tags"] == ["a"]
    assert Rule.from_dict(d).digest == r.digest
    pack = RulePack.from_rules([r])
    assert pack.signals == {"x"} and pack.monitor().push({"x": 0})["r1"].verdict == "pending"
