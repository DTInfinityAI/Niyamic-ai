# SPDX-License-Identifier: Apache-2.0
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_demo_notebook_code_runs(capsys):
    nb = json.loads((ROOT / "examples" / "callcentre_bfsi" / "demo.ipynb").read_text())
    src = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        exec(compile(src, "demo.ipynb", "exec"), {})
    finally:
        os.chdir(cwd)
    out = capsys.readouterr().out
    assert "FAIL  no_offer_after_refusal at turn 14" in out and "Suite: **PASS**" in out
