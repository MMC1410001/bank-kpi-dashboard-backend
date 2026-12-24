"""
Our own session, issued after a hand-off token is verified. The hand-off token
is single-use and lives ~2 minutes, so the dashboard needs its own credential
for the API calls that follow.

Stateless: a signed JWT in an HttpOnly cookie, no server-side store. Keeps the
API's DB role SELECT-only (a session table would need INSERT/DELETE) and avoids
Redis. Trade-off: a session cannot be revoked before it expires — mitigated by
a short TTL. Swap this module for a server-side store if that is ever needed.
"""
from __future__ import annotations

import logging
import time
import uuid

import jwt
from fastapi import Request, Response

from . import config

logger = logging.getLogger(__name__)

# Symmetric is fine here: the same service signs and verifies. (The hand-off
# token uses asymmetric keys so we never hold a minting capability.)
_SESSION_ALG = "HS256"
_SESSION_ISS = "acmebank-kpi-backend"
_SESSION_AUD = "acmebank-kpi-session"


class SessionError(Exception):
    """No valid session on the request."""


def _secret() -> str:
    secret = config.SESSION_SECRET
    if not secret:
        raise SessionError("SESSION_SECRET is not configured")
    if len(secret) < 32:
        # A short secret is brute-forceable, which would let an attacker mint
        # a session for any employee. Refuse rather than warn.
        raise SessionError("SESSION_SECRET must be at least 32 characters")
    return secret


def issue_session(response: Response, ecode: str) -> None:
    """Attach a fresh signed session cookie identifying `ecode`.

    A NEW session id (jti) is generated on every exchange, so a pre-existing
    cookie value can never be reused — this is what prevents session fixation.
    """
    now = int(time.time())
    token = jwt.encode(
        {
            "sub": ecode,
            "iss": _SESSION_ISS,
            "aud": _SESSION_AUD,
            "iat": now,
            "exp": now + config.SESSION_TTL_SECONDS,
            "jti": uuid.uuid4().hex,
        },
        _secret(),
        algorithm=_SESSION_ALG,
    )
    response.set_cookie(
        key=config.SESSION_COOKIE_NAME,
        value=token,
        max_age=config.SESSION_TTL_SECONDS,
        httponly=True,
        secure=config.SESSION_COOKIE_SECURE,
        samesite=config.SESSION_COOKIE_SAMESITE,
        path=config.SESSION_COOKIE_PATH,
    )
    logger.info("session issued for ecode %r (ttl %ss)", ecode, config.SESSION_TTL_SECONDS)


def clear_session(response: Response) -> None:
    """Remove the session cookie.

    The path must match the one it was set with — a browser treats
    (name, domain, path) as the identity of a cookie, so deleting with a
    different path silently leaves the original in place.
    """
    response.delete_cookie(
        key=config.SESSION_COOKIE_NAME,
        path=config.SESSION_COOKIE_PATH,
        httponly=True,
        secure=config.SESSION_COOKIE_SECURE,
        samesite=config.SESSION_COOKIE_SAMESITE,
    )


def read_session_ecode(request: Request) -> str:
    """
    Return the employee code from the request's session cookie.

    This is the ONLY way an authenticated endpoint learns which employee is
    asking. Nothing here reads the path, query string, or a header — so a
    caller cannot influence which employee's data is returned.
    """
    raw = request.cookies.get(config.SESSION_COOKIE_NAME)
    if not raw:
        raise SessionError("no session cookie")

    try:
        claims = jwt.decode(
            raw,
            _secret(),
            algorithms=[_SESSION_ALG],   # pinned, never from the token header
            audience=_SESSION_AUD,
            issuer=_SESSION_ISS,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_aud": True,
                "verify_iss": True,
                "require": ["exp", "iat", "sub", "iss", "aud"],
            },
        )
    except jwt.InvalidTokenError as exc:
        raise SessionError(f"invalid session cookie: {type(exc).__name__}") from exc

    ecode = claims.get("sub")
    if not isinstance(ecode, str) or not ecode.strip():
        raise SessionError("session cookie has no subject")
    return ecode.strip()
