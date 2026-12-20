# SPDX-License-Identifier: Apache-2.0
"""Bearer-token checks for the HTTP transport.

Two verifiers, both implementing the MCP SDK's ``TokenVerifier`` protocol:

- :class:`StaticTokenVerifier`: one shared token from the ``NIYAMIC_AI_MCP_TOKEN`` secret,
  compared in constant time on HMAC digests. For a single machine or a private network.
- :class:`EntraTokenVerifier`: Microsoft Entra ID access tokens (JWT), checked against the
  tenant's signing keys, issuer, audience and expiry, and required to carry a role or scope.
  For Microsoft Foundry and other Azure clients.

The stdio transport needs neither: whoever starts the process already controls it.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Any

from niyamic_ai.secrets import get_secret

log = logging.getLogger("niyamic_ai.mcp.auth")

TOKEN_NAME = "NIYAMIC_AI_MCP_TOKEN"
MIN_TOKEN_LENGTH = 32


def _access_token(**kwargs: Any) -> Any:
    from mcp.server.auth.provider import AccessToken

    return AccessToken(**kwargs)


class StaticTokenVerifier:
    def __init__(self, token: str | None = None, *, scopes: list[str] | None = None):
        if token is None:
            secret = get_secret(TOKEN_NAME, required=False)
            if secret is None:
                raise ValueError(f"--auth token needs the {TOKEN_NAME} secret (an environment "
                                 "variable or the Niyamic-ai secrets file)")
            token = secret.reveal()
        if len(token) < MIN_TOKEN_LENGTH:
            raise ValueError(f"{TOKEN_NAME} must be at least {MIN_TOKEN_LENGTH} characters; "
                             "generate one with: python -c \"import secrets; "
                             "print(secrets.token_urlsafe(32))\"")
        self._key = hashlib.sha256(b"niyamic-ai-mcp-token").digest()
        self._expected = self._mac(token)
        self.scopes = scopes or ["niyamic_ai"]

    def _mac(self, token: str) -> bytes:
        return hmac.new(self._key, token.encode(), hashlib.sha256).digest()

    async def verify_token(self, token: str) -> Any:
        if not hmac.compare_digest(self._mac(token), self._expected):
            return None
        return _access_token(token="static", client_id="niyamic-ai-static-token",
                             scopes=self.scopes, expires_at=None)


class EntraTokenVerifier:
    """Validate Entra ID v2.0 access tokens issued for this server's app registration.

    Args:
        tenant_id: the directory (tenant) id.
        audience: the server app's Application ID URI or client id (the token's ``aud``).
        required_roles: app roles, any one of which the token must carry (``roles`` claim),
            e.g. ``Niyamic-ai.Run`` granted to Foundry's managed identity.
        required_scopes: delegated scopes, any one of which suffices (``scp`` claim).
    """

    def __init__(self, tenant_id: str, audience: str, *, required_roles: list[str] | None = None,
                 required_scopes: list[str] | None = None, jwks_client: Any = None,
                 authority: str = "https://login.microsoftonline.com"):
        if not tenant_id or not audience:
            raise ValueError("Entra auth needs a tenant id and an audience")
        if not (required_roles or required_scopes):
            raise ValueError("Entra auth needs at least one required role or scope")
        self.issuer = f"{authority}/{tenant_id}/v2.0"
        self.audience = audience
        self.required_roles = set(required_roles or [])
        self.required_scopes = set(required_scopes or [])
        if jwks_client is None:
            import jwt

            jwks_client = jwt.PyJWKClient(f"{authority}/{tenant_id}/discovery/v2.0/keys",
                                          cache_keys=True, lifespan=3600)
        self._jwks = jwks_client

    def check(self, token: str) -> dict[str, Any] | None:
        import jwt

        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.audience,
                                issuer=self.issuer,
                                options={"require": ["exp", "iat", "iss", "aud"]})
        except Exception as exc:  # any failure is a rejection; never log the token
            log.info("rejected an Entra token: %s", type(exc).__name__)
            return None
        roles = set(claims.get("roles") or [])
        scopes = set(str(claims.get("scp") or "").split())
        if not (roles & self.required_roles or scopes & self.required_scopes):
            log.info("rejected an Entra token without a required role or scope")
            return None
        return claims

    async def verify_token(self, token: str) -> Any:
        import anyio

        claims = await anyio.to_thread.run_sync(self.check, token)
        if claims is None:
            return None
        granted = sorted((set(claims.get("roles") or []) | set(
            str(claims.get("scp") or "").split())) & (self.required_roles | self.required_scopes))
        return _access_token(token="entra", client_id=str(claims.get("azp") or
                                                          claims.get("appid") or "entra"),
                             scopes=granted, expires_at=int(claims.get("exp", time.time())),
                             subject=claims.get("sub"),
                             claims={"iss": claims.get("iss"), "oid": claims.get("oid")})
