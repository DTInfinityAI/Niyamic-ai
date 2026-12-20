# SPDX-License-Identifier: Apache-2.0
"""Regex recognisers with checksum validation, resolved without overlaps."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

# Verhoeff tables (dihedral group D5)
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def verhoeff_ok(number: str) -> bool:
    """True if the digit string passes the Verhoeff check (used by Aadhaar)."""
    d = _digits(number)
    if not d:
        return False
    c = 0
    for i, ch in enumerate(reversed(d)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def luhn_ok(number: str) -> bool:
    """True if the digit string passes the Luhn check (used by payment cards)."""
    d = _digits(number)
    if len(d) < 12:
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass(frozen=True)
class Finding:
    kind: str
    start: int
    end: int


@dataclass(frozen=True)
class Redacted:
    text: str
    findings: tuple[Finding, ...]

    @property
    def kinds(self) -> list[str]:
        return sorted({f.kind for f in self.findings})


@dataclass(frozen=True)
class _Rec:
    kind: str
    pattern: re.Pattern
    priority: int  # lower wins on overlap
    check: Callable[[str], bool] | None = None
    group: int | str = 0


_SEP = r"[ \-]?"
RECOGNISERS: list[_Rec] = [
    _Rec("EMAIL", re.compile(r"\b[\w.+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+\b"), 10),
    _Rec("UPI", re.compile(r"\b[\w.\-]{2,64}@[A-Za-z]{2,32}\b(?!\.)"), 11),
    _Rec(
        "CARD",
        re.compile(r"(?<!\d)(?:\d{4}" + _SEP + r"){3}\d{1,7}(?!\d)|(?<!\d)\d{13,19}(?!\d)"),
        20,
        lambda s: 13 <= len(_digits(s)) <= 19 and luhn_ok(s),
    ),
    _Rec(
        "AADHAAR",
        re.compile(r"(?<!\d)[2-9]\d{3}" + _SEP + r"\d{4}" + _SEP + r"\d{4}(?!\d)"),
        21,
        lambda s: len(_digits(s)) == 12 and verhoeff_ok(s),
    ),
    _Rec("PAN", re.compile(r"\b[A-Za-z]{3}[PCHFATBLJGpchfatbljg][A-Za-z]\d{4}[A-Za-z]\b"), 30),
    _Rec("IFSC", re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b"), 31),
    _Rec(
        "PHONE",
        re.compile(r"(?<![\w+])(?:\+91[ \-]?|0091[ \-]?|0)?[6-9]\d{4}[ \-]?\d{5}(?!\d)"),
        40,
    ),
    _Rec(
        "OTP",
        re.compile(
            r"\b(?:otp|one[- ]time password|pin|m-?pin|cvv|password|passcode)\b"
            r"[^\d\n]{0,25}(?P<v>\d{3,8})(?!\d)",
            re.IGNORECASE,
        ),
        15,
        group="v",
    ),
    _Rec(
        "BANK_ACCOUNT",
        re.compile(
            r"\b(?:a/?c|acct|account|khata)(?:\s*(?:no\.?|number|num|#))?[^\d\n]{0,15}"
            r"(?P<v>\d(?:[ \-]?\d){8,17})(?!\d)",
            re.IGNORECASE,
        ),
        25,
        group="v",
    ),
]


class Redactor:
    def __init__(self, use_presidio: bool = False, kinds: set[str] | None = None) -> None:
        self.kinds = kinds
        self._presidio = None
        if use_presidio:
            try:
                from presidio_analyzer import AnalyzerEngine  # type: ignore[import-not-found]
            except ImportError as e:  # pragma: no cover - optional dependency
                raise ImportError(
                    "pip install presidio-analyzer to redact names and addresses") from e
            self._presidio = AnalyzerEngine()  # pragma: no cover

    def find(self, text: str) -> list[Finding]:
        cands: list[tuple[int, int, int, str]] = []
        for r in RECOGNISERS:
            if self.kinds is not None and r.kind not in self.kinds:
                continue
            for m in r.pattern.finditer(text):
                s, e = m.span(r.group)
                if r.check and not r.check(text[s:e]):
                    continue
                cands.append((r.priority, s, e, r.kind))
        if self._presidio is not None:  # pragma: no cover - optional dependency
            for res in self._presidio.analyze(text=text, language="en",
                                              entities=["PERSON", "LOCATION"]):
                cands.append((50, res.start, res.end, "NAME" if res.entity_type == "PERSON"
                              else "ADDRESS"))
        cands.sort(key=lambda c: (c[0], c[1]))
        taken: list[Finding] = []
        for _, s, e, kind in cands:
            if all(e <= f.start or s >= f.end for f in taken):
                taken.append(Finding(kind, s, e))
        return sorted(taken, key=lambda f: f.start)

    def redact(self, text: str) -> Redacted:
        findings = self.find(text)
        out, pos = [], 0
        for f in findings:
            out.append(text[pos:f.start])
            out.append(f"[{f.kind}]")
            pos = f.end
        out.append(text[pos:])
        return Redacted("".join(out), tuple(findings))


_default = Redactor()


def redact(text: str) -> Redacted:
    """Redact with the default recognisers."""
    return _default.redact(text)


def redact_obj(obj, redactor: Redactor | None = None):
    """Redact every string inside a JSON-like object (dicts, lists, tuples)."""
    r = redactor or _default
    if isinstance(obj, str):
        return r.redact(obj).text
    if isinstance(obj, dict):
        return {k: redact_obj(v, r) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v, r) for v in obj]
    return obj
