# SPDX-License-Identifier: Apache-2.0
"""Every outbound network client in the code must be listed in docs/DATA_FLOWS.md."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENT = re.compile(
    r"urlopen\(|^\s*import requests|^\s*import httpx|from httpx|httpx\.(Async)?Client|aiohttp|"
    r"anthropic\.(Async)?Anthropic\(|Langfuse\(|socket\.create_connection|"
    r"streamablehttp_client|sse_client|AIProjectClient\(|http\.client\.|websockets\.connect|"
    r"opentelemetry",
    re.MULTILINE,
)


def test_every_outbound_client_is_documented():
    doc = (ROOT / "docs" / "DATA_FLOWS.md").read_text(encoding="utf-8")
    missing = []
    for base in ("niyamic_ai", "deploy", "scripts"):
        for f in sorted((ROOT / base).rglob("*.py")):
            rel = f.relative_to(ROOT).as_posix()
            if CLIENT.search(f.read_text(encoding="utf-8")) and f"`{rel}`" not in doc:
                missing.append(rel)
    assert not missing, f"add these to docs/DATA_FLOWS.md: {missing}"


def test_documented_files_exist():
    doc = (ROOT / "docs" / "DATA_FLOWS.md").read_text(encoding="utf-8")
    for rel in re.findall(r"`((?:niyamic_ai|deploy|scripts)/[\w/.-]+\.py)`", doc):
        assert (ROOT / rel).exists(), rel
