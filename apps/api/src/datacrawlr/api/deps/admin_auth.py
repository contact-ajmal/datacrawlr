"""Admin API-key gate for the ``/v1/admin`` sub-tree.

Auth model is intentionally trivial: one shared secret in
``settings.admin_api_key`` checked against the ``X-Admin-Key`` header.
Operator-only surface, never hit by end users — so a single key is
adequate and we avoid the overhead of a real auth stack.

Behaviour:

    * Missing header → 401.
    * Header present but doesn't match → 403.
    * Server has no key configured (empty string) → 503; the admin tree
      is effectively disabled.

Use :func:`secrets.compare_digest` for the comparison so a slow-leak
timing oracle can't pull the key character-by-character.
"""

from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, status
from fastapi.security import APIKeyHeader

from datacrawlr.settings import get_settings

# The APIKeyHeader is wired in mainly for the OpenAPI docs — it tells
# Swagger UI to render an authorize-with-header box for any route that
# depends on this gate. The actual check happens in :func:`require_admin_key`.
admin_key_scheme = APIKeyHeader(
    name="X-Admin-Key",
    auto_error=False,
    description="Operator-only admin secret. Set ADMIN_API_KEY in .env.local.",
    scheme_name="AdminKey",
)


async def require_admin_key(x_admin_key: str | None = Header(default=None)) -> None:
    """Reject the request if the admin header is missing / wrong."""
    configured = get_settings().admin_api_key
    if not configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin API is disabled (ADMIN_API_KEY not configured).",
        )
    if not x_admin_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Admin-Key header.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    if not secrets.compare_digest(x_admin_key, configured):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin key.",
        )


__all__ = ["admin_key_scheme", "require_admin_key"]
