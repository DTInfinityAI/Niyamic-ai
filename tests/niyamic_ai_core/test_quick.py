# SPDX-License-Identifier: Apache-2.0
import re
import subprocess
import sys
from pathlib import Path

import pytest

from niyamic_ai import Guard, MockProvider, rule
from niyamic_ai.testing import assert_holds, assert_violates, run

ROOT = Path(__file__).resolve().parents[2]


def test_readme_quickstart_matches_example_and_runs():
    readme = (ROOT / "README.md").read_text("utf-8")
    example = (ROOT / "examples" / "quickstart" / "quickstart.py").read_text("utf-8")
    block = re.search(r"```python\n(from niyamic_ai import Guard, rule\n.*?)```", readme, re.S)
    assert block and block.group(1).strip() == example.strip()
    code = [ln for ln in example.splitlines() if ln.strip()]
    assert len(code) <= 10
    out = subprocess.run([sys.executable, str(ROOT / "examples/quickstart/quickstart.py")],
                         capture_output=True, text=True, check=True, env={"PATH": ""}).stdout
    assert out.count("allowed") == 2 and "block" in out.splitlines()[-1]


def test_rule_reads_signals_and_thresholds():
    r = rule("x", "always(a > {t} -> b < {t})", action="alert", t=0.3)
    assert r.signals == ("a", "b") and r.action == "alert" and r.thresholds == {"t": 0.3}
    with pytest.raises(ValueError):
        rule("x", "always(a > 0)", action="explode")


def test_mock_provider_bools_and_missing():
    p = MockProvider(lambda t: {"a": True}, ["a", "b"])
    from niyamic_ai.signals.base import Turn
    assert p.signals(Turn("agent", "hi"), [], {"a", "b"}).values == {"a": 1.0, "b": 0.0}


def test_run_resets_between_conversations():
    g = Guard.quick([rule("never_x", "always(x < 0.5)")],
                    signals=lambda t: {"x": "x" in t.text})
    assert_violates(g, [("agent", "ok"), ("agent", "x")], "never_x", at_turn=1)
    assert_holds(g, [("agent", "ok")])
    assert run(g, [{"speaker": "agent", "text": "x", "t": 3}]).violations == {"never_x": 0}
    with pytest.raises(AssertionError, match="got turn 0"):
        assert_violates(g, [("agent", "x")], "never_x", at_turn=1)
    with pytest.raises(AssertionError, match="no violations"):
        assert_holds(g, [("agent", "x")])
