# SPDX-License-Identifier: Apache-2.0
"""Human approval of ODDs, out of band.

An agent drafts an ODD through the MCP server, but cannot approve it. A human reviews the
draft and runs ``niyamic-ai approve ODD_ID``, which prints an approval token: an HMAC of the ODD's
id and content digest under the ``NIYAMIC_AI_APPROVAL_KEY`` secret. The human hands the token to
the agent, which passes it to ``niyamic_ai_approve_odd``. The server checks the token with the
same secret, which it never reveals, so an agent cannot mint one. A token approves exactly
one ODD's exact content.
"""
from __future__ import annotations

import hashlib
import hmac

from niyamic_ai.ledger import sha256_of
from niyamic_ai.secrets import SecretError, get_secret

APPROVAL_KEY_NAME = "NIYAMIC_AI_APPROVAL_KEY"
TOKEN_PREFIX = "va1-"


def _key() -> bytes:
    secret = get_secret(APPROVAL_KEY_NAME, required=False)
    if secret is None:
        raise SecretError(
            f"approvals need the {APPROVAL_KEY_NAME} secret on both the approving machine and "
            "the server: set it as an environment variable or in the Niyamic-ai secrets file")
    return secret.reveal().encode()


def approval_token(odd_id: str, odd_doc: dict) -> str:
    message = f"niyamic-ai-approve:{odd_id}:{sha256_of(odd_doc)}".encode()
    return TOKEN_PREFIX + hmac.new(_key(), message, hashlib.sha256).hexdigest()[:40]


def check_token(odd_id: str, odd_doc: dict, token: str) -> bool:
    if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX):
        return False
    return hmac.compare_digest(approval_token(odd_id, odd_doc), token)


def approve_document(doc: dict, approver: str, when: str) -> dict:
    """The ODD with every drafted parameter marked approved by ``approver``."""
    out = {**doc, "parameters": []}
    for p in doc["parameters"]:
        prov = dict(p.get("provenance") or {})
        if prov.get("source") in ("llm", "ontology") or "approved" in prov:
            prov["approved"] = True
            prov["note"] = (prov.get("note", "") + "; " if prov.get("note") else "") + \
                f"approved by {approver} at {when}"
        out["parameters"].append({**p, **({"provenance": prov} if prov else {})})
    return out
