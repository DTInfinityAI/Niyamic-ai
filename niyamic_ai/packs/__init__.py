# SPDX-License-Identifier: Apache-2.0
"""Rule packs shipped with Niyamic-ai. ``pack_path("bfsi")`` returns the folder."""

from importlib import resources
from pathlib import Path


def pack_path(name: str = "bfsi") -> Path:
    p = Path(str(resources.files("niyamic_ai.packs") / name))
    if not p.is_dir():
        raise FileNotFoundError(f"no built-in rule pack {name!r}")
    return p
