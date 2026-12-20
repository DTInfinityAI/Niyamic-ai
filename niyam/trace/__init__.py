# SPDX-License-Identifier: Apache-2.0
"""Tamper-evident decision records.

A trace is a JSON Lines file. Every record carries ``prev`` (the previous record's
hash) and ``hash`` (SHA-256 of the record's canonical JSON without ``hash`` and
``mac``). Editing, deleting, inserting or reordering a record breaks the chain at
that point. With a key (``NIYAM_TRACE_KEY``), each record also carries an
HMAC-SHA256 ``mac`` so that someone who can rewrite the whole file still cannot
forge it.

``niyam verify <trace.jsonl>`` checks a trace; ``replay`` re-runs the recorded
signals through the rules and checks that every recorded verdict follows.
"""

from niyam.trace.chain import (
    GENESIS,
    TraceError,
    TraceReader,
    TraceWriter,
    VerifyResult,
    canonical,
    is_trace,
    read_trace,
    record_hash,
    replay,
    verify_trace,
)

__all__ = [
    "GENESIS",
    "TraceError",
    "TraceReader",
    "TraceWriter",
    "VerifyResult",
    "canonical",
    "is_trace",
    "read_trace",
    "record_hash",
    "replay",
    "verify_trace",
]
