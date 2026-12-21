# SPDX-License-Identifier: Apache-2.0
"""The README and docs show rendered diagram images that are kept in sync with their sources."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIAGRAMS = ROOT / "docs" / "diagrams"
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
RAW_MAIN = "https://raw.githubusercontent.com/DTInfinityAI/Niyamic-ai/main/"


def test_no_raw_mermaid_in_docs():
    for doc in DOCS:
        assert "```mermaid" not in doc.read_text("utf-8"), (
            f"{doc.name}: put the diagram in docs/diagrams/*.mmd and render it")


def test_diagram_images_exist():
    for doc in DOCS:
        for src in re.findall(r'<img src="([^"]+\.png)"', doc.read_text("utf-8")):
            # The README uses absolute links to this repo's main branch so images also
            # show on PyPI; check those against the local file too.
            local = src.removeprefix(RAW_MAIN)
            assert not local.startswith("http"), f"{doc.name}: image from another site {src}"
            base = ROOT if local != src else doc.parent
            assert (base / local).is_file(), f"{doc.name}: missing image {src}"


def test_rendered_diagrams_match_sources():
    manifest = json.loads((DIAGRAMS / "manifest.json").read_text("utf-8"))
    sources = sorted(DIAGRAMS.glob("*.mmd"))
    assert sources and set(manifest) == {p.stem for p in sources}
    for p in sources:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        assert manifest[p.stem] == digest, (
            f"{p.name} changed since it was rendered: run python scripts/render_diagrams.py")
        assert p.with_suffix(".png").is_file()


def test_every_diagram_is_used():
    text = "".join(doc.read_text("utf-8") for doc in DOCS)
    for p in DIAGRAMS.glob("*.mmd"):
        assert f"diagrams/{p.stem}.png" in text, f"{p.stem} is not shown anywhere"
