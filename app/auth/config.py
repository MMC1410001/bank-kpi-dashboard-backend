"""
Auth configuration. Every feature defaults OFF, so a missing env var fails
closed rather than open.
"""
from __future__ import annotations

import os

# Imported for its side effect: app.config loads the repo-root .env. Without it
# every lookup below silently takes its default when the app starts without
# pre-exported env vars.
from .. import config as _app_config  # noqa: F401

# --- Hand-off token verification -------------------------------------------

# Allow-list, never read from the token header: otherwise an attacker sets
# alg=HS256 and signs with our public key as the HMAC secret.
HANDOFF_ALGORITHMS: list[str] = [
    a.strip()
    for a in (os.environ.get("HANDOFF_JWT_ALGORITHMS") or "RS256").split(",")
    if a.strip()
]

# RS256 -> HRMS public key (verify only, harmless if disclosed).
# HS256 -> shared secret, which can also MINT tokens for any employee.
HANDOFF_JWT_KEY = os.environ.get("HANDOFF_JWT_KEY")
HANDOFF_JWT_KEY_FILE = os.environ.get("HANDOFF_JWT_KEY_FILE")

# Both checked exactly. `aud` prevents a token minted for another AcmeHR
# module from authenticating here.
HANDOFF_ISSUER = os.environ.get("HANDOFF_JWT_ISSUER")
HANDOFF_AUDIENCE = os.environ.get("HANDOFF_JWT_AUDIENCE")

# "Ecode" per AcmeHR's sample token (2026-08-05). Case-sensitive, and
# configurable in case they change it.
HANDOFF_ECODE_CLAIM = os.environ.get("HANDOFF_JWT_ECODE_CLAIM") or "Ecode"

# Our own ceiling, independent of the `exp` the HRMS sets: a token only has to
# survive one redirect, and one captured from a log stays usable until it
# expires. 0 disables.
HANDOFF_MAX_AGE_SECONDS = int(os.environ.get("HANDOFF_JWT_MAX_AGE_SECONDS") or 300)
HANDOFF_LEEWAY_SECONDS = int(os.environ.get("HANDOFF_JWT_LEEWAY_SECONDS") or 30)


# --- Our session (issued after a hand-off token is verified) ----------------

# Separate from the hand-off key: different owner and rotation schedule.
SESSION_SECRET = os.environ.get("SESSION_SECRET")

SESSION_COOKIE_NAME = os.environ.get("SESSION_COOKIE_NAME") or "kpi_session"
SESSION_TTL_SECONDS = int(os.environ.get("SESSION_TTL_SECONDS") or 1800)  # 30 min

# Defaults true; set false only for local http dev.
SESSION_COOKIE_SECURE = (
    os.environ.get("SESSION_COOKIE_SECURE", "true").strip().lower() != "false"
)

# 'lax' suits a top-level redirect from the ESS app. In an iframe the cookie is
# third-party and lax/strict block it, needing 'none' + CSRF defences.
SESSION_COOKIE_SAMESITE = (
    os.environ.get("SESSION_COOKIE_SAMESITE") or "lax"
).strip().lower()

# Scope the cookie to our mount point when the app is served as an IIS
# application inside the HRMS site (e.g. "/kpi-dashboard"). At the default "/"
# the browser attaches our session token to every request for the HOST
# application too, so it reaches their code and their access logs. Set this to
# the same sub-path as the frontend's VITE_BASE_PATH, without a trailing slash.
SESSION_COOKIE_PATH = (os.environ.get("SESSION_COOKIE_PATH") or "/").strip()

# Fixed by config, never taken from the request — that would be an open redirect.
# Must carry the mount sub-path when the app is served as an IIS application
# inside the HRMS site (e.g. "/kpi-dashboard/"): the browser resolves this
# against the site root, so a bare "/" would land on the host application.
POST_LOGIN_REDIRECT = os.environ.get("POST_LOGIN_REDIRECT") or "/"


# --- Dev-only switches, all default OFF ------------------------------------

def _flag(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in ("1", "true", "yes")


# Serves the throwaway minter that stands in for the HRMS (auth/dev_mint.py).
AUTH_DEV_MINT_ENABLED = _flag("AUTH_DEV_MINT_ENABLED")
DEV_MINT_PRIVATE_KEY = os.environ.get("DEV_MINT_PRIVATE_KEY")
DEV_MINT_PRIVATE_KEY_FILE = os.environ.get("DEV_MINT_PRIVATE_KEY_FILE")

def load_handoff_key() -> str | None:
    """Hand-off verification key, from file or inline PEM."""
    if HANDOFF_JWT_KEY_FILE:
        with open(HANDOFF_JWT_KEY_FILE, "r", encoding="utf-8") as fh:
            return fh.read()
    if HANDOFF_JWT_KEY:
        # "\n" escapes so a PEM fits on one env-var line.
        return HANDOFF_JWT_KEY.replace("\\n", "\n")
    return None


def load_dev_mint_key() -> str | None:
    """Signing key for the dev-only minter."""
    if DEV_MINT_PRIVATE_KEY_FILE:
        with open(DEV_MINT_PRIVATE_KEY_FILE, "r", encoding="utf-8") as fh:
            return fh.read()
    if DEV_MINT_PRIVATE_KEY:
        return DEV_MINT_PRIVATE_KEY.replace("\\n", "\n")
    return None
