# SPDX-License-Identifier: Apache-2.0
"""The GUI's document library: folders of every kind of PDF, through the HTTP API."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("pypdf")

from starlette.testclient import TestClient  # noqa: E402

from niyamic_ai.gui.app import create_app  # noqa: E402
from niyamic_ai.gui.docs import DocsError, clean_path  # noqa: E402
from niyamic_ai.mcp.service import NiyamicAiService  # noqa: E402
from niyamic_ai.mcp.workspace import Workspace  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fakes"))
from pdfs import write_corpus  # noqa: E402

TOKEN = "gui-token-for-tests-0123456789abcdef0123"


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("NIYAMIC_AI_SECRETS_FILE", str(tmp_path / "none.env"))
    root = tmp_path / "ws"
    root.mkdir()
    svc = NiyamicAiService(Workspace(root))
    yield svc
    svc.close()


@pytest.fixture
def client(service):
    return TestClient(create_app(service), base_url="http://127.0.0.1")


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    folder = tmp_path_factory.mktemp("corpus")
    return folder, write_corpus(folder)


def put(client, path, data, **kw):
    return client.post("/api/docs/upload", data={"path": path}, files={"file": ("x", data)}, **kw)


def upload_corpus(client, corpus):
    folder, expected = corpus
    results = {}
    for rel in expected:
        results[rel] = put(client, f"Library/{rel}", (folder / rel).read_bytes())
    return results


def test_every_kind_of_pdf(client, corpus):
    _, expected = corpus
    results = upload_corpus(client, corpus)
    for rel, kind in expected.items():
        r = results[rel]
        if kind == "reject":
            assert r.status_code == 400 and "not a PDF" in r.json()["error"], rel
            continue
        assert r.status_code == 200, (rel, r.text)
        assert r.json()["kind"] == kind, (rel, r.json())
    by_path = {d["path"]: d for d in client.get("/api/docs").json()["files"]}
    survey = by_path["Library/Surveys/2026/Hull survey (300 pages).pdf"]
    assert survey["pages"] == 300 and survey["text_chars"] > 10000
    assert by_path["Library/Restricted/Password protected.pdf"]["encrypted"] is True
    locked = by_path["Library/Restricted/Owner locked (opens).pdf"]
    assert locked["encrypted"] and locked["kind"] == "text" and locked["pages"] == 1
    assert by_path["Library/Forms/Inspection sign-off.pdf"]["forms"] is True
    assert by_path["Library/Forms/With JavaScript.pdf"]["javascript"] is True
    assert by_path["Library/Surveys/2026/Scanned inspection.pdf"]["text_chars"] == 0
    assert "Library/Ünïcode 文書/Spécification.pdf" in by_path


def test_folder_tree_and_search(client, corpus):
    upload_corpus(client, corpus)
    tree = client.get("/api/docs").json()
    folders = {f["path"]: f for f in tree["folders"]}
    assert folders["Library/Surveys"]["files"] == 3
    assert folders["Library/Surveys/2026"]["files"] == 2
    assert folders[""]["files"] == len(tree["files"]) == 12
    hits = client.get("/api/docs/search", params={"q": "thruster fault"}).json()
    assert hits[0]["path"] == "Library/Manuals/ROV Pilot Manual.pdf"
    assert "‹" in hits[0]["snippet"]
    hits = client.get("/api/docs/search", params={"q": "wall thickness 12.50"}).json()
    assert any("Hull survey" in h["path"] for h in hits)
    assert client.get("/api/docs/search", params={"q": "spécification"}).json()  # by name
    assert client.get("/api/docs/search", params={"q": '" OR 1=1 --'}).status_code == 200


def test_preview_links_are_signed_and_short_lived(service, corpus):
    client = TestClient(create_app(service, token=TOKEN), base_url="http://127.0.0.1")
    auth = {"Authorization": f"Bearer {TOKEN}"}
    folder, _ = corpus
    rel = "Manuals/ROV Pilot Manual.pdf"
    assert put(client, rel, (folder / rel).read_bytes()).status_code == 401
    assert put(client, rel, (folder / rel).read_bytes(), headers=auth).status_code == 200
    assert client.get("/api/docs/link", params={"path": rel}).status_code == 401
    link = client.get("/api/docs/link", params={"path": rel}, headers=auth).json()
    r = client.get(link["url"])  # no bearer token: the signature is the credential
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    forged = link["url"].replace("sig=", "sig=0")
    assert client.get(forged).status_code == 403
    other = link["url"].replace("ROV", "XYZ")
    assert client.get(other).status_code == 403
    gui_app = create_app(service, token=TOKEN)  # a restarted server has a new key
    assert TestClient(gui_app, base_url="http://127.0.0.1").get(link["url"]).status_code == 403


def test_preview_link_expiry(service, corpus, monkeypatch):
    client = TestClient(create_app(service), base_url="http://127.0.0.1")
    folder, _ = corpus
    put(client, "a.pdf", (folder / "Manuals/ROV Pilot Manual.pdf").read_bytes())
    link = client.get("/api/docs/link", params={"path": "a.pdf"}).json()
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 3600)
    assert client.get(link["url"]).status_code == 403


def test_text_and_downloads_are_sandboxed(client):
    hostile = b"<script>alert(1)</script> plain text"
    assert put(client, "notes/readme.txt", hostile).status_code == 200
    link = client.get("/api/docs/link", params={"path": "notes/readme.txt"}).json()
    r = client.get(link["url"])
    assert r.headers["content-type"].startswith("text/plain")
    assert r.headers["content-security-policy"].startswith("sandbox")
    d = client.get("/api/docs/download", params={"path": "notes/readme.txt"})
    assert d.headers["content-type"] == "application/octet-stream"
    assert d.headers["content-disposition"].startswith("attachment")
    assert d.headers["content-security-policy"].startswith("sandbox")
    put(client, "drawings/plan.dwg", b"AC1032 binary")
    assert client.get("/api/docs/link", params={"path": "drawings/plan.dwg"}).status_code == 400


@pytest.mark.parametrize("path, message", [
    ("../../etc/passwd.txt", "not allowed"), ("/etc/x.pdf", "absolute"),
    ("C:/Windows/x.pdf", "absolute"), ("a/../../b.pdf", "not allowed"),
    (".hidden/x.pdf", "not allowed"), ("a/.env.txt", "not allowed"),
    ("con.pdf", "reserved"), ("a/b\x00c.pdf", "not allowed"),
    ("tool.exe", "not accepted"), ("page.html", "not accepted"), ("logo.svg", "not accepted"),
    ("script.js", "not accepted"), ("noextension", "not accepted"),
])
def test_paths_and_types_refused(client, path, message):
    r = put(client, path, b"%PDF-1.7\n")
    assert r.status_code == 400 and message in r.json()["error"], (path, r.text)


def test_nothing_escapes_the_library(client, service, tmp_path):
    put(client, "ok/file.txt", b"hello")
    files = Path(service.ws.dir) / "docs" / "files"
    assert (files / "ok" / "file.txt").read_bytes() == b"hello"
    for bad in ("../../../x", "..%2F..%2Fx", "/etc/passwd"):
        assert client.get("/api/docs/download", params={"path": bad}).status_code == 400
        assert client.delete("/api/docs", params={"path": bad}).status_code == 400
    assert not any(p.name == "x" for p in tmp_path.rglob("x"))


def test_replace_delete_and_conflicts(client):
    assert put(client, "a/b.txt", b"one").json()["size"] == 3
    assert put(client, "a/b.txt", b"three").json()["size"] == 5  # replaced
    assert put(client, "a/b.txt/c.txt", b"x").status_code == 400  # file where a folder goes
    assert put(client, "a", b"x").status_code == 400
    put(client, "a/sub/c.txt", b"x")
    assert client.delete("/api/docs", params={"path": "a"}).json()["removed"] == 2
    assert client.get("/api/docs").json()["files"] == []
    assert client.delete("/api/docs", params={"path": "a"}).status_code == 400
    assert put(client, "empty.txt", b"").status_code == 400


def test_clean_path_unit():
    assert str(clean_path("Folder\\Sub\\file.pdf")) == "Folder/Sub/file.pdf"
    assert str(clean_path("./a//b/./c.pdf")) == "a/b/c.pdf"
    with pytest.raises(DocsError):
        clean_path("/".join(["d"] * 40) + "/x.pdf")
    with pytest.raises(DocsError):
        clean_path("a" * 201 + ".pdf")
