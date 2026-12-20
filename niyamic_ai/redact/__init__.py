# SPDX-License-Identifier: Apache-2.0
"""Redact Indian personal identifiers from text before it is stored, logged or exported.

Recognisers: Aadhaar (Verhoeff check digit), PAN, Indian mobile numbers, email,
card numbers (Luhn check), IFSC, UPI IDs, bank account numbers (in context), OTPs,
PINs and CVVs (in context). Names and addresses need Microsoft Presidio
(``pip install presidio-analyzer``); pass ``use_presidio=True`` to add it.

>>> redact("Call me on +91 98765 43210, PAN ABCPE1234F").text
'Call me on [PHONE], PAN [PAN]'
"""

from niyamic_ai.redact.core import (
    Finding,
    Redacted,
    Redactor,
    luhn_ok,
    redact,
    redact_obj,
    verhoeff_ok,
)

__all__ = ["Finding", "Redacted", "Redactor", "luhn_ok", "redact", "redact_obj", "verhoeff_ok"]
