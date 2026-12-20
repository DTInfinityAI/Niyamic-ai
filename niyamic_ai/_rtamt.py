"""Import RTAMT on every supported Python.

RTAMT pins ``antlr4-python3-runtime==4.7``. That runtime, and the parsers RTAMT generated
with it, do ``from typing.io import TextIO``. ``typing.io`` was removed in Python 3.13,
so a plain ``import rtamt`` fails there. Newer ANTLR runtimes cannot load RTAMT's
parsers, so the fix is to provide ``typing.io`` before RTAMT is imported. On Python
3.10-3.12 the real module exists and nothing is changed.

Import RTAMT through this module: ``from niyamic_ai._rtamt import rtamt``.
"""

from __future__ import annotations

import sys
import types
import typing

# On Python <= 3.12, importing typing registers "typing.io" in sys.modules.
if "typing.io" not in sys.modules:
    _io = types.ModuleType("typing.io")
    _io.IO = typing.IO  # type: ignore[attr-defined]
    _io.TextIO = typing.TextIO  # type: ignore[attr-defined]
    _io.BinaryIO = typing.BinaryIO  # type: ignore[attr-defined]
    sys.modules["typing.io"] = _io

import rtamt  # noqa: E402

__all__ = ["rtamt"]
