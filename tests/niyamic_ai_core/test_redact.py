# SPDX-License-Identifier: Apache-2.0
import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyamic_ai.redact import Redactor, luhn_ok, redact, redact_obj, verhoeff_ok


def _verhoeff_digit(num: str) -> str:
    for d in "0123456789":
        if verhoeff_ok(num + d):
            return d
    raise AssertionError


def _luhn_digit(num: str) -> str:
    for d in "0123456789":
        if luhn_ok(num + d):
            return d
    raise AssertionError


@pytest.mark.parametrize(
    "text,kind",
    [
        ("call 9876543210 now", "PHONE"),
        ("call +91-98765-43210", "PHONE"),
        ("mail ravi.k@example.co.in", "EMAIL"),
        ("pay ravi@okicici", "UPI"),
        ("PAN is ABCPE1234F", "PAN"),
        ("IFSC SBIN0001234", "IFSC"),
        ("card 4111 1111 1111 1111", "CARD"),
        ("OTP is 482913", "OTP"),
        ("my pin: 4321", "OTP"),
        ("account number 123456789012", "BANK_ACCOUNT"),
        ("a/c no. 50100 12345 678", "BANK_ACCOUNT"),
    ],
)
def test_recognisers(text, kind):
    r = redact(text)
    assert f"[{kind}]" in r.text and kind in r.kinds


def test_aadhaar_requires_valid_verhoeff():
    base = "23456789012"
    good = base + _verhoeff_digit(base)
    bad = base + str((int(_verhoeff_digit(base)) + 1) % 10)
    assert redact(f"aadhaar {good[:4]} {good[4:8]} {good[8:]}").kinds == ["AADHAAR"]
    assert "AADHAAR" not in redact(f"aadhaar {bad[:4]} {bad[4:8]} {bad[8:]}").kinds


def test_card_requires_luhn():
    assert "CARD" not in redact("ref 4111 1111 1111 1112").kinds


def test_no_false_positive_on_plain_text():
    assert redact("Your dispute DSP-20931 is resolved in 7 working days.").findings == ()


def test_checksums():
    assert not verhoeff_ok("") and not luhn_ok("123")
    assert luhn_ok("4111111111111111")


def test_kind_filter_and_redact_obj():
    r = Redactor(kinds={"EMAIL"})
    assert r.redact("x@y.com 9876543210").text == "[EMAIL] 9876543210"
    obj = {"a": ["mail x@y.com", 3], "b": ("9876543210",)}
    assert redact_obj(obj) == {"a": ["mail [EMAIL]", 3], "b": ["[PHONE]"]}


@given(st.text(alphabet="0123456789", min_size=11, max_size=11))
def test_every_valid_aadhaar_is_redacted(digits):
    if digits[0] in "01":
        digits = "2" + digits[1:]
    num = digits + _verhoeff_digit(digits)
    assert redact(f"id {num}").text == "id [AADHAAR]"


@given(st.text(alphabet="0123456789", min_size=15, max_size=15))
def test_every_luhn_card_is_redacted(digits):
    num = "4" + digits[1:] + _luhn_digit("4" + digits[1:])
    out = redact(f"card {num}").text
    assert num not in out
