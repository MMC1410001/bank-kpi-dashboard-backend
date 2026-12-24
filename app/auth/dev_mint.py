"""
DEV-ONLY THROWAWAY — delete this file once the real hand-off is live.

Stands in for the HRMS so the hand-off can be exercised end to end, minting
tokens exactly as AcmeHR eventually will. That is what lets us prove the
verifier correctly rejects tampered, expired, replayed and wrongly-signed
tokens.

Registered only when AUTH_DEV_MINT_ENABLED=true (default false), requires a dev
signing key, and logs a warning whenever active.

Generate a dev key pair:
    openssl genrsa -out dev_private.pem 2048
    openssl rsa -in dev_private.pem -pubout -out dev_public.pem
"""
from __future__ import annotations

import logging
import time
import uuid

import jwt
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from . import config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dev/handoff", tags=["dev-only"])


def _sign(ecode: str, *, ttl: int, alg: str) -> str:
    key = config.load_dev_mint_key()
    if not key:
        raise HTTPException(
            status_code=503,
            detail="Dev minter has no signing key (set DEV_MINT_PRIVATE_KEY_FILE).",
        )
    now = int(time.time())
    # Mirrors AcmeHR's real token shape (sample, 2026-08-05): the configured
    # ecode claim name, and nbf rather than iat. Testing against a different
    # shape than production would send would defeat the point of this minter.
    return jwt.encode(
        {
            config.HANDOFF_ECODE_CLAIM: ecode,
            "iss": config.HANDOFF_ISSUER,
            "aud": config.HANDOFF_AUDIENCE,
            "nbf": now,
            "exp": now + ttl,
            "jti": str(uuid.uuid4()),
        },
        key,
        algorithm=alg,
    )


@router.get("/token")
def mint_token(ecode: str, ttl: int = 120) -> dict:
    """Mint a hand-off token for `ecode` (dev stand-in for the HRMS)."""
    token = _sign(ecode, ttl=ttl, alg=config.HANDOFF_ALGORITHMS[0])
    logger.warning("DEV minter issued a hand-off token for ecode %r", ecode)
    return {"token": token, "launch_url": f"/auth/launch?token={token}"}


@router.get("/launch")
def mint_and_launch(ecode: str, ttl: int = 120):
    """
    Mint a token and redirect straight into /auth/launch — i.e. simulate an
    employee tapping the KPI Dashboard icon in the ESS app.
    """
    token = _sign(ecode, ttl=ttl, alg=config.HANDOFF_ALGORITHMS[0])
    logger.warning("DEV minter simulating ESS launch for ecode %r", ecode)
    return RedirectResponse(url=f"/auth/launch?token={token}", status_code=303)
