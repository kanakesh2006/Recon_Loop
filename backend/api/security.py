"""Access control applied to every /api route."""

from __future__ import annotations

import hmac
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from backend.config import access_token, cors_origins


def require_access(request: Request) -> None:
    """Reject writes from other sites and, if ACCESS_TOKEN is set, unknown callers."""
    if request.method == "POST":
        _reject_cross_site(request)
    expected = access_token()
    if not expected:
        return
    scheme, _, presented = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        presented.strip().encode(), expected.encode()
    ):
        raise HTTPException(
            status_code=401,
            detail="A valid access token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _reject_cross_site(request: Request) -> None:
    """CORS hides responses but does not stop the request: a form or multipart POST from
    any website would still reach a server on the visitor's machine or network.
    """
    origin = request.headers.get("origin")
    if origin is None:  # not a browser
        return
    same_host = urlsplit(origin).netloc == request.headers.get("host")
    if not same_host and origin not in cors_origins():
        raise HTTPException(status_code=403, detail="This origin is not allowed.")
