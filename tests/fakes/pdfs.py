# SPDX-License-Identifier: Apache-2.0
"""A corpus of PDF kinds for tests, written byte by byte (no PDF library needed to read it).

``write_corpus(folder)`` creates, in nested folders:

- text PDFs: PDF 1.4, PDF 2.0, and a 300-page one;
- scanned (image-only) and blank pages;
- an AcroForm form, and one with a JavaScript OpenAction;
- password-protected and owner-locked PDFs (these two need pypdf to write);
- corrupt, truncated and fake (not a PDF) files;
- names with spaces and non-ASCII characters.
"""
from __future__ import annotations

import zlib
from pathlib import Path


def _pdf(page_streams: list[bytes], *, version: str = "1.7", catalog_extra: str = "",
         extra_objects: list[str] | None = None, resources: str = "", annots: str = "") -> bytes:
    """A valid PDF: catalog, pages, one content stream per page, Helvetica, xref."""
    objs: list[bytes] = []
    n_pages = len(page_streams)
    font_id = 3
    first_page = 4 + len(extra_objects or [])
    kids = " ".join(f"{first_page + 2 * i} 0 R" for i in range(n_pages))
    objs.append(f"<< /Type /Catalog /Pages 2 0 R {catalog_extra} >>".encode())
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for extra in extra_objects or []:
        objs.append(extra.encode())
    for i, stream in enumerate(page_streams):
        content_id = first_page + 2 * i + 1
        objs.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                     f"/Resources << /Font << /F1 {font_id} 0 R >> {resources} >> "
                     f"/Contents {content_id} 0 R {annots} >>").encode())
        objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream
                    + b"\nendstream")
    out = bytearray(f"%PDF-{version}\n%\xe2\xe3\xcf\xd3\n".encode("latin-1"))
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _text(lines: list[str]) -> bytes:
    ops = ["BT /F1 12 Tf 72 720 Td 14 TL"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"({safe}) Tj T*")
    ops.append("ET")
    return "\n".join(ops).encode("latin-1")


def text_pdf(lines: list[str], version: str = "1.7") -> bytes:
    return _pdf([_text(lines)], version=version)


def scanned_pdf() -> bytes:
    """One page that is only an image (as a scanner produces): no text layer."""
    w = h = 64
    pixels = bytes((x * 4 + y * 2) % 256 for y in range(h) for x in range(w))
    data = zlib.compress(pixels)
    image = (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceGray "
             f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(data)} >>\nstream\n")
    # The image object needs binary data, so splice it into the generic builder's output.
    marker = "IMAGEDATA"
    pdf = _pdf([b"q 468 0 0 648 72 72 cm /Im1 Do Q"], extra_objects=[image + marker],
               resources="/XObject << /Im1 4 0 R >>")
    head, tail = pdf.split(marker.encode())
    body = head + data + b"\nendstream" + tail
    # Rebuild the xref, since the splice moved every later object.
    return _rebuild_xref(body)


def _rebuild_xref(pdf: bytes) -> bytes:
    import re

    body = pdf[:pdf.rindex(b"xref\n")]
    offsets = {int(m.group(1)): m.start() for m in re.finditer(rb"(?m)^(\d+) 0 obj", body)}
    n = max(offsets) + 1
    xref = len(body)
    out = bytearray(body)
    out += f"xref\n0 {n}\n0000000000 65535 f \n".encode()
    for i in range(1, n):
        out += f"{offsets[i]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {n} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def form_pdf() -> bytes:
    field = "<< /FT /Tx /T (inspector) /V (J. Smith) /Rect [72 600 300 620] /Type /Annot " \
            "/Subtype /Widget /P 5 0 R >>"
    return _pdf([_text(["Inspection sign-off form", "Inspector name and date below."])],
                catalog_extra="/AcroForm << /Fields [4 0 R] >>", extra_objects=[field],
                annots="/Annots [4 0 R]")


def javascript_pdf() -> bytes:
    action = "<< /S /JavaScript /JS (app.alert\\('hello'\\);) >>"
    return _pdf([_text(["This PDF carries a JavaScript open action.", "It must never run."])],
                catalog_extra="/OpenAction 4 0 R", extra_objects=[action])


def long_pdf(pages: int = 300) -> bytes:
    return _pdf([_text([f"Pressure vessel survey, page {i + 1}",
                        f"Wall thickness reading {i * 0.01 + 12:.2f} mm at station {i}"])
                 for i in range(pages)])


def encrypted_pdf(user_password: str, owner_password: str) -> bytes:
    from io import BytesIO

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(BytesIO(text_pdf(
        ["Confidential hull integrity assessment", "Restricted distribution only"]))))
    writer.encrypt(user_password=user_password, owner_password=owner_password,
                   algorithm="AES-128")
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def write_corpus(folder: Path, *, with_encrypted: bool = True) -> dict[str, str]:
    """Write the corpus; returns {relative path: expected kind} (``reject`` for refusals)."""
    files: dict[str, tuple[bytes, str]] = {
        "Manuals/ROV Pilot Manual.pdf": (text_pdf(
            ["Remotely operated vehicle pilot manual", "Pre-dive checklist and tether care",
             "Thruster fault recovery procedure"]), "text"),
        "Manuals/PDF 2.0 sample.pdf": (text_pdf(
            ["A document written to the PDF 2.0 standard", "ISO 32000-2 header"],
            version="2.0"), "text"),
        "Surveys/2026/Hull survey (300 pages).pdf": (long_pdf(), "text"),
        "Surveys/2026/Scanned inspection.pdf": (scanned_pdf(), "scanned"),
        "Surveys/Blank page.pdf": (_pdf([b""]), "scanned"),
        "Forms/Inspection sign-off.pdf": (form_pdf(), "text"),
        "Forms/With JavaScript.pdf": (javascript_pdf(), "text"),
        "Ünïcode 文書/Spécification.pdf": (text_pdf(
            ["Specification for subsea connectors", "Pressure rating and seal materials"]),
            "text"),
        "Damaged/Corrupt.pdf": (b"%PDF-1.7\n1 0 obj << /Type /Catalog /Pages 9 0 R >>\n"
                                b"this is not a valid object stream\n%%EOF", "unreadable"),
        "Damaged/Truncated.pdf": (long_pdf(3)[:400], "unreadable"),
        "Damaged/Not really a PDF.pdf": (b"Hello, I am a text file wearing a .pdf name.\n",
                                         "reject"),
    }
    if with_encrypted:
        files["Restricted/Password protected.pdf"] = (encrypted_pdf("secret", "owner-pw"),
                                                      "encrypted")
        files["Restricted/Owner locked (opens).pdf"] = (encrypted_pdf("", "owner-pw"), "text")
    expected = {}
    for rel, (data, kind) in files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        expected[rel] = kind
    return expected


if __name__ == "__main__":
    import sys

    for path, kind in write_corpus(Path(sys.argv[1])).items():
        print(f"{kind:11s} {path}")
