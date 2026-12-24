"""
Verification of the identity hand-off token from the HRMS / ESS app.

Security-critical: this decides whose incentive data the caller may see. Each
check below guards a known bypass — see the comment at the check itself. The
ecode is only ever read from the VERIFIED claim set.
"""
from __future__ import annotations

import logging
import threading
import time

import jwt

from . import config

logger = logging.getLogger(__name__)


class HandoffError(Exception):
    """Token could not be verified. The message is for LOGS, never for the
    HTTP response — a detailed reason tells an attacker what to change."""


class HandoffNotConfigured(HandoffError):
    """No verification key configured, so no token can be trusted."""


# Replay protection. In-process, so two known limits: with multiple workers a
# token can be replayed once per worker, and the set is lost on restart. Needs
# Redis or a DB table to close those. Window is bounded by
# HANDOFF_MAX_AGE_SECONDS regardless.
_seen_jti: dict[str, float] = {}
_seen_lock = threading.Lock()


def _consume_jti(jti: str, expires_at: float) -> bool:
    """Record a jti as used. False if it was already used (replay)."""
    now = time.time()
    with _seen_lock:
        # Opportunistic prune so the dict cannot grow without bound.
        if len(_seen_jti) > 10_000:
            for k, exp in list(_seen_jti.items()):
                if exp < now:
                    _seen_jti.pop(k, None)
        if _seen_jti.get(jti, 0) > now:
            return False
        _seen_jti[jti] = expires_at
        return True


def verify_handoff_token(token: str) -> str:
    """
    Verify a hand-off token and return the employee code it asserts.

    Raises HandoffError on any problem; callers must return a generic error to
    the client and log the detail server-side.
    """
    key = config.load_handoff_key()
    if not key:
        raise HandoffNotConfigured(
            "No hand-off verification key configured "
            "(set HANDOFF_JWT_KEY or HANDOFF_JWT_KEY_FILE)."
        )

    if not config.HANDOFF_AUDIENCE or not config.HANDOFF_ISSUER:
        # Refuse to run half-configured: without aud/iss we would accept a
        # token minted for a different system.
        raise HandoffNotConfigured(
            "HANDOFF_JWT_AUDIENCE and HANDOFF_JWT_ISSUER must both be set."
        )

    try:
        claims = jwt.decode(
            token,
            key=key,
            # Explicit allow-list — the token cannot choose its own algorithm.
            algorithms=config.HANDOFF_ALGORITHMS,
            audience=config.HANDOFF_AUDIENCE,
            issuer=config.HANDOFF_ISSUER,
            leeway=config.HANDOFF_LEEWAY_SECONDS,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
                "verify_nbf": True,
                "verify_aud": True,
                "verify_iss": True,
                # Reject a token that omits any of these rather than treating
                # a missing claim as "nothing to check". iat/nbf are not here
                # because either one satisfies the age check below; requiring
                # both would reject AcmeHR's tokens, which carry only nbf.
                "require": ["exp", "iss", "aud", "jti"],
            },
        )
    except jwt.InvalidTokenError as exc:
        # Bad signature, expiry, wrong aud/iss, malformed, or disallowed alg.
        raise HandoffError(f"token rejected: {type(exc).__name__}: {exc}") from exc

    # --- independent maximum-age ceiling ---------------------------------
    # Anchored on iat, or nbf when absent: .NET's JwtSecurityTokenHandler emits
    # nbf by default and AcmeHR's tokens carry no iat. Both mark the start
    # of the token's life, so either bounds the age. Requiring one of the two is
    # what keeps this a real check — a token with neither has no age to measure.
    if config.HANDOFF_MAX_AGE_SECONDS > 0:
        issued_at = claims.get("iat")
        anchor = "iat"
        if not isinstance(issued_at, (int, float)) or isinstance(issued_at, bool):
            issued_at = claims.get("nbf")
            anchor = "nbf"
        if not isinstance(issued_at, (int, float)) or isinstance(issued_at, bool):
            raise HandoffError("token rejected: neither iat nor nbf present/numeric")
        age = time.time() - float(issued_at)
        if age > config.HANDOFF_MAX_AGE_SECONDS + config.HANDOFF_LEEWAY_SECONDS:
            raise HandoffError(
                f"token rejected: age {age:.0f}s (by {anchor}) exceeds permitted "
                f"{config.HANDOFF_MAX_AGE_SECONDS}s"
            )

    # --- single use ------------------------------------------------------
    jti = claims.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise HandoffError("token rejected: jti missing or not a string")
    if not _consume_jti(jti, float(claims.get("exp", time.time() + 300))):
        raise HandoffError(f"token rejected: jti {jti!r} already used (replay)")

    # --- the ecode, from VERIFIED claims only ----------------------------
    ecode = claims.get(config.HANDOFF_ECODE_CLAIM)
    if not isinstance(ecode, str) or not ecode.strip():
        raise HandoffError(
            f"token rejected: claim {config.HANDOFF_ECODE_CLAIM!r} missing or empty"
        )
    ecode = ecode.strip()

    # The master's ECode is NVARCHAR(10); anything far longer or containing
    # control characters is not a real code and must not reach the DB layer.
    if len(ecode) > 32 or any(ch < " " for ch in ecode):
        raise HandoffError("token rejected: implausible employee code")

    logger.info("hand-off token verified for ecode %r (jti %s)", ecode, jti)
    return ecode
