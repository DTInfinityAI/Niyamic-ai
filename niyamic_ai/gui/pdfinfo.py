# SPDX-License-Identifier: Apache-2.0
"""Inspect one PDF in an isolated child process: ``python -I -m niyamic_ai.gui.pdfinfo FILE``.

Uploaded PDFs are untrusted, and some are crafted to make parsers hang or exhaust memory.
:func:`inspect_pdf` therefore runs this module in a separate process, with a time limit and
(on POSIX) a memory limit, and reads one JSON object from its stdout:

``kind``
    ``text`` (has a text layer), ``scanned`` (pages but no extractable text: image-only or
    scanned; needs OCR to be searchable), ``encrypted`` (needs a password to open),
    ``empty`` (no pages) or ``unreadable`` (damaged or not parseable).

Also: ``pages``; ``encrypted``, plus whether it opened without a password (owner-locked PDFs
do); ``title``, ``author`` and ``producer``; ``forms`` (has AcroForm fields);
``javascript`` (contains JavaScript actions, which are reported, never run); ``text`` (up
to ``MAX_TEXT`` characters, for search); ``truncated``; and ``error``.

Nothing in the PDF is executed: pypdf only parses it.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_TEXT = 2_000_000          # characters kept for search
MAX_TEXT_PAGES = 2000         # pages read for text
TIMEOUT_S = 90
MEMORY_LIMIT = 2 * 1024**3    # bytes, POSIX only


def _meta(reader: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        info = reader.metadata or {}
        for key, name in (("/Title", "title"), ("/Author", "author"), ("/Producer", "producer")):
            value = info.get(key)
            if value:
                out[name] = str(value)[:300]
    except Exception:  # metadata is optional and often malformed
        pass
    return out


def _has_javascript(reader: Any) -> bool:
    try:
        root = reader.trailer["/Root"]
        names = root.get("/Names")
        if names is not None and "/JavaScript" in names.get_object():
            return True
        if "/OpenAction" in root:
            action = root["/OpenAction"].get_object()
            if isinstance(action, dict) and action.get("/S") == "/JavaScript":
                return True
    except Exception:
        pass
    return False


def analyse(path: str) -> dict[str, Any]:
    """The JSON-able description of one PDF (runs inside the child process)."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    out: dict[str, Any] = {"kind": "unreadable", "pages": 0, "encrypted": False,
                           "opened": False, "forms": False, "javascript": False,
                           "text": "", "truncated": False}
    try:
        reader = PdfReader(path, strict=False)
    except (PdfReadError, ValueError, OSError, KeyError, TypeError) as exc:
        out["error"] = f"not a readable PDF: {type(exc).__name__}: {str(exc)[:200]}"
        return out
    except Exception as exc:  # any parser failure means "unreadable", not a crash
        out["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        return out
    if reader.is_encrypted:
        out["encrypted"] = True
        try:
            opened = reader.decrypt("") != 0   # owner-password-only PDFs open with ""
        except Exception:
            opened = False
        out["opened"] = opened
        if not opened:
            out["kind"] = "encrypted"
            out["error"] = "password protected: text and page count need the password"
            return out
    try:
        pages = len(reader.pages)
    except Exception as exc:
        out["error"] = f"page tree unreadable: {type(exc).__name__}"
        return out
    out["pages"] = pages
    out.update(_meta(reader))
    try:
        out["forms"] = bool(reader.get_fields())
    except Exception:
        pass
    out["javascript"] = _has_javascript(reader)
    if pages == 0:
        out["kind"] = "empty"
        return out
    parts: list[str] = []
    size = 0
    errors = 0
    for i, page in enumerate(reader.pages):
        if i >= MAX_TEXT_PAGES or size >= MAX_TEXT:
            out["truncated"] = True
            break
        try:
            text = page.extract_text() or ""
        except Exception:
            errors += 1
            continue
        if text.strip():
            parts.append(text)
            size += len(text)
    text = "\n".join(parts)
    out["text"] = text[:MAX_TEXT]
    out["truncated"] = out["truncated"] or len(text) > MAX_TEXT
    # A text layer means real words, not a stray page number on a scanned document.
    words = sum(1 for w in text.split() if len(w) > 1)
    out["kind"] = "text" if words >= max(3, pages) else "scanned"
    if errors:
        out["error"] = f"text could not be read on {errors} page(s)"
    return out


def _limit_memory() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    except (ImportError, ValueError, OSError):
        pass


def inspect_pdf(path: str | Path, timeout_s: float = TIMEOUT_S) -> dict[str, Any]:
    """Run :func:`analyse` on ``path`` in a child process; never raises."""
    kwargs: dict[str, Any] = {}
    if sys.platform != "win32":
        kwargs["preexec_fn"] = _limit_memory
    try:
        done = subprocess.run([sys.executable, "-I", "-m", "niyamic_ai.gui.pdfinfo", str(path)],
                              capture_output=True, timeout=timeout_s, check=False, **kwargs)
    except subprocess.TimeoutExpired:
        return {"kind": "unreadable", "pages": 0, "text": "",
                "error": f"inspection took longer than {timeout_s:.0f} s and was stopped"}
    except OSError as exc:
        return {"kind": "unreadable", "pages": 0, "text": "", "error": f"inspection failed: {exc}"}
    try:
        return json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        detail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        if "No module named 'pypdf'" in detail[0]:
            return {"kind": "unindexed", "pages": 0, "text": "",
                    "error": "pypdf is not installed (pip install niyamic-ai[gui])"}
        return {"kind": "unreadable", "pages": 0, "text": "",
                "error": f"inspection failed: {detail[0][:200] or 'killed (memory limit?)'}"}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(analyse(sys.argv[1])))
