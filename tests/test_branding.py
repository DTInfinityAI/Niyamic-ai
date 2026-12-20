# SPDX-License-Identifier: Apache-2.0
"""No tracked file uses the project's former names (scripts/check_branding.sh)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("bash") is None or not (ROOT / ".git").exists(),
                    reason="needs bash and a git checkout")
def test_branding_check_passes():
    result = subprocess.run(["bash", str(ROOT / "scripts" / "check_branding.sh")],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
