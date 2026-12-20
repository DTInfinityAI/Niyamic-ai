# SPDX-License-Identifier: Apache-2.0
"""Document library for the GUI: folders of PDFs (and other reference documents).

Files are stored under ``<workspace>/.niyamic-ai/docs/files/`` with their folder structure. An
SQLite index (``index.sqlite``) records each file's size, SHA-256, type and, for PDFs, what
:mod:`niyamic_ai.gui.pdfinfo` found. A full-text table makes PDF and text contents searchable.

Paths come from the browser (a folder upload sends each file's relative path), so every path
is rebuilt from validated components:
- no ``..``, no absolute paths, no drive letters, no control or reserved characters;
- no hidden (dot) names;
- at most 32 levels deep and 200 characters per name.

The result is checked again to lie inside the library directory. Only allowlisted extensions
are accepted. Executables, scripts, HTML and SVG are refused, so nothing stored here can run
in the browser or on the server.
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

MAX_FILE = 512 * 1024 * 1024          # per file
MAX_LIBRARY = 50 * 1024**3            # whole library
MAX_DEPTH = 32
MAX_NAME = 200

# Extension -> (category, preview). Preview: "pdf" and "image" are shown in the browser,
# "text" as plain text, None is download only.
ALLOWED: dict[str, tuple[str, str | None]] = {
    ".pdf": ("pdf", "pdf"),
    ".txt": ("text", "text"), ".md": ("text", "text"), ".csv": ("text", "text"),
    ".json": ("text", "text"), ".yaml": ("text", "text"), ".yml": ("text", "text"),
    ".xml": ("text", "text"), ".log": ("text", "text"),
    ".png": ("image", "image"), ".jpg": ("image", "image"), ".jpeg": ("image", "image"),
    ".gif": ("image", "image"), ".webp": ("image", "image"),
    ".tif": ("image", None), ".tiff": ("image", None), ".bmp": ("image", None),
    ".docx": ("office", None), ".doc": ("office", None), ".xlsx": ("office", None),
    ".xls": ("office", None), ".pptx": ("office", None), ".ppt": ("office", None),
    ".odt": ("office", None), ".ods": ("office", None), ".odp": ("office", None),
    ".rtf": ("office", None),
    ".dwg": ("cad", None), ".dxf": ("cad", None), ".step": ("cad", None),
    ".stp": ("cad", None), ".iges": ("cad", None), ".igs": ("cad", None),
    ".stl": ("cad", None),
}
PREVIEW_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
                 ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"|?*\\]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    path TEXT PRIMARY KEY,
    folder TEXT NOT NULL,
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    category TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    uploaded REAL NOT NULL,
    kind TEXT,
    pages INTEGER,
    encrypted INTEGER,
    forms INTEGER,
    javascript INTEGER,
    title TEXT,
    author TEXT,
    text_chars INTEGER,
    note TEXT
);
CREATE INDEX IF NOT EXISTS docs_folder ON docs(folder);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_text USING fts5(path UNINDEXED, body);
"""


class DocsError(ValueError):
    """A refused path, type or size."""


def clean_path(raw: str) -> PurePosixPath:
    """A safe relative path from a browser-supplied one, or DocsError."""
    if not isinstance(raw, str) or not raw.strip():
        raise DocsError("empty path")
    text = unicodedata.normalize("NFC", raw.replace("\\", "/")).strip()
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise DocsError("absolute paths are not allowed")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts:
        raise DocsError("empty path")
    if len(parts) > MAX_DEPTH:
        raise DocsError(f"folders nest deeper than {MAX_DEPTH} levels")
    for part in parts:
        if part == ".." or part.startswith("."):
            raise DocsError(f"path component {part!r} is not allowed")
        if len(part) > MAX_NAME or _BAD_CHARS.search(part) or part.endswith((" ", ".")):
            raise DocsError(f"name {part[:60]!r} has characters that are not allowed")
        if part.split(".")[0].lower() in _RESERVED:
            raise DocsError(f"name {part!r} is reserved")
    return PurePosixPath(*parts)


def clean_folder(raw: str) -> str:
    return "" if not raw or raw.strip("/ ") == "" else str(clean_path(raw))


class Library:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.files = self.root / "files"
        self.files.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "index.sqlite"
        self._lock = threading.RLock()
        with self._conn() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        with self._lock:
            db = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
            db.row_factory = sqlite3.Row
            try:
                yield db
            finally:
                db.close()

    def _target(self, rel: PurePosixPath) -> Path:
        target = (self.files / Path(*rel.parts)).resolve()
        base = self.files.resolve()
        if base not in target.parents:
            raise DocsError("path escapes the library")
        return target

    def used_bytes(self) -> int:
        with self._conn() as db:
            return int(db.execute("SELECT COALESCE(SUM(size), 0) FROM docs").fetchone()[0])

    # --- writes -----------------------------------------------------------------------

    def add(self, raw_path: str, stream: BinaryIO, *, inspect: Any = None) -> dict[str, Any]:
        """Store one uploaded file at ``raw_path``; replaces a file at the same path."""
        rel = clean_path(raw_path)
        ext = PurePosixPath(rel.name).suffix.lower()
        if ext not in ALLOWED:
            raise DocsError(f"{rel.name}: file type {ext or '(none)'} is not accepted")
        category = ALLOWED[ext][0]
        target = self._target(rel)
        for parent in target.parents:  # a file may not sit where a folder must go
            if parent == self.files.resolve():
                break
            if parent.is_file():
                raise DocsError(f"{parent.name} is a file, not a folder")
        if target.is_dir():
            raise DocsError(f"{rel} is a folder")
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        fd, tmp_name = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as out:
                head = b""
                while chunk := stream.read(1024 * 1024):
                    if not head:
                        head = chunk[:1024]
                    size += len(chunk)
                    if size > MAX_FILE:
                        raise DocsError(f"{rel.name} is larger than {MAX_FILE // 2**20} MB")
                    digest.update(chunk)
                    out.write(chunk)
            if size == 0:
                raise DocsError(f"{rel.name} is empty")
            if ext == ".pdf" and b"%PDF-" not in head:
                raise DocsError(f"{rel.name} is not a PDF (no %PDF header)")
            if self.used_bytes() + size > MAX_LIBRARY:
                raise DocsError("the document library is full")
            os.replace(tmp_name, target)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        info = {"kind": None, "pages": None, "text": ""}
        if ext == ".pdf":
            from niyamic_ai.gui.pdfinfo import inspect_pdf

            info = (inspect or inspect_pdf)(target)
        elif category == "text":
            info = {"kind": "text", "text": target.read_bytes()[:2_000_000].decode(
                "utf-8", "replace")}
        row = {
            "path": str(rel), "folder": str(rel.parent) if str(rel.parent) != "." else "",
            "name": rel.name, "ext": ext, "category": category, "size": size,
            "sha256": digest.hexdigest(), "uploaded": time.time(), "kind": info.get("kind"),
            "pages": info.get("pages"), "encrypted": int(bool(info.get("encrypted"))),
            "forms": int(bool(info.get("forms"))),
            "javascript": int(bool(info.get("javascript"))),
            "title": info.get("title"), "author": info.get("author"),
            "text_chars": len(info.get("text") or ""), "note": info.get("error"),
        }
        with self._conn() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM docs WHERE path = ?", (row["path"],))
            db.execute("DELETE FROM docs_text WHERE path = ?", (row["path"],))
            db.execute(f"INSERT INTO docs ({', '.join(row)}) VALUES "
                       f"({', '.join('?' for _ in row)})", tuple(row.values()))
            if info.get("text"):
                db.execute("INSERT INTO docs_text (path, body) VALUES (?, ?)",
                           (row["path"], info["text"]))
            db.execute("COMMIT")
        return self._public(row)

    def delete(self, raw_path: str) -> int:
        """Delete a file, or a folder with everything in it; returns files removed."""
        rel = clean_path(raw_path)
        target = self._target(rel)
        prefix = str(rel)
        with self._conn() as db:
            rows = db.execute("SELECT path FROM docs WHERE path = ? OR path LIKE ? ESCAPE '\\'",
                              (prefix, _like_prefix(prefix))).fetchall()
            db.execute("BEGIN IMMEDIATE")
            for r in rows:
                db.execute("DELETE FROM docs WHERE path = ?", (r["path"],))
                db.execute("DELETE FROM docs_text WHERE path = ?", (r["path"],))
            db.execute("COMMIT")
        if target.is_dir():
            shutil.rmtree(target)
        elif target.is_file():
            target.unlink()
        else:
            if not rows:
                raise DocsError(f"no document or folder {prefix}")
        return len(rows)

    # --- reads ------------------------------------------------------------------------

    @staticmethod
    def _public(row: Any) -> dict[str, Any]:
        d = dict(row)
        for k in ("encrypted", "forms", "javascript"):
            d[k] = bool(d.get(k))
        d["preview"] = ALLOWED.get(d["ext"], (None, None))[1]
        return d

    def tree(self) -> dict[str, Any]:
        """Every folder with its file count and size, and every file."""
        with self._conn() as db:
            rows = [self._public(r) for r in db.execute("SELECT * FROM docs ORDER BY path")]
        folders: dict[str, dict[str, Any]] = {"": {"path": "", "files": 0, "size": 0}}
        for r in rows:
            parts = r["folder"].split("/") if r["folder"] else []
            for i in range(len(parts) + 1):
                key = "/".join(parts[:i])
                f = folders.setdefault(key, {"path": key, "files": 0, "size": 0})
                f["files"] += 1
                f["size"] += r["size"]
        return {"folders": sorted(folders.values(), key=lambda f: f["path"]), "files": rows,
                "used": sum(r["size"] for r in rows), "limit": MAX_LIBRARY}

    def get(self, raw_path: str) -> tuple[dict[str, Any], Path]:
        rel = clean_path(raw_path)
        with self._conn() as db:
            row = db.execute("SELECT * FROM docs WHERE path = ?", (str(rel),)).fetchone()
        target = self._target(rel)
        if row is None or not target.is_file():
            raise DocsError(f"no document {rel}")
        return self._public(row), target

    def search(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        """Full-text search over PDF and text contents, plus file and folder names."""
        words = re.findall(r"\w+", query or "", flags=re.UNICODE)[:12]
        if not words:
            return []
        fts = " ".join('"' + w.replace('"', "") + '"*' for w in words)
        out: dict[str, dict[str, Any]] = {}
        with self._conn() as db:
            for r in db.execute(
                    "SELECT d.*, snippet(docs_text, 1, '‹', '›', ' … ', 16) "
                    "AS snip FROM docs_text JOIN docs d ON d.path = docs_text.path "
                    "WHERE docs_text MATCH ? ORDER BY rank LIMIT ?", (fts, limit)):
                d = self._public(r)
                d["snippet"] = r["snip"]
                out[d["path"]] = d
            like = "%" + "%".join(w.replace("%", "").replace("_", "") for w in words) + "%"
            for r in db.execute("SELECT * FROM docs WHERE path LIKE ? OR title LIKE ? LIMIT ?",
                                (like, like, limit)):
                out.setdefault(r["path"], {**self._public(r), "snippet": None})
        return list(out.values())[:limit]


def _like_prefix(prefix: str) -> str:
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"


def media_type(ext: str) -> str:
    return PREVIEW_TYPES.get(ext) or mimetypes.types_map.get(ext, "application/octet-stream")
