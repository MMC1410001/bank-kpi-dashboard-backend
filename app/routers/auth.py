"""
Identity hand-off endpoints.

    GET  /auth/launch?token=<jwt>   the URL the ESS app redirects to
    GET  /auth/session              who am I? (frontend uses this for 401s)
    POST /auth/logout               clear the session

/auth/launch is a GET because a browser redirect is a GET. A form POST would
keep the token out of logs and history, but needs an auto-submitting form on the
HRMS side, so GET is the pragmatic default.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ..auth import config as auth_config
from ..auth import session as session_mod
from ..auth.handoff import HandoffError, HandoffNotConfigured, verify_handoff_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


class SessionInfo(BaseModel):
    ecode: str


@router.get("/launch")
def launch(token: str, response: Response):
    """Exchange a hand-off token for our own session.

    Redirects to a clean URL so the token does not linger in the address bar,
    history, or a later `Referer`. Errors are generic — naming the failed check
    would hand an attacker a checklist; the reason is logged server-side.
    """
    try:
        ecode = verify_handoff_token(token)
    except HandoffNotConfigured as exc:
        # An operational fault (missing key), not a bad request.
        logger.error("hand-off not configured: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Sign-in is temporarily unavailable.",
        ) from exc
    except HandoffError as exc:
        logger.warning("hand-off rejected: %s", exc)
        raise HTTPException(
            status_code=401,
            detail="Sign-in failed. Please reopen the dashboard from the HR portal.",
        ) from exc

    # From our config, never the request: a caller-supplied target would make
    # this an open redirect.
    redirect = RedirectResponse(url=auth_config.POST_LOGIN_REDIRECT, status_code=303)
    session_mod.issue_session(redirect, ecode)
    return redirect


@router.get("/session", response_model=SessionInfo)
def whoami(request: Request) -> SessionInfo:
    """Report the signed-in employee; the frontend uses this to detect a lapsed
    session on load."""
    try:
        ecode = session_mod.read_session_ecode(request)
    except session_mod.SessionError as exc:
        logger.info("no valid session: %s", exc)
        raise HTTPException(status_code=401, detail="Not signed in.") from exc
    return SessionInfo(ecode=ecode)


@router.post("/logout")
def logout(response: Response) -> dict:
    """Clear the session cookie."""
    session_mod.clear_session(response)
    return {"status": "signed out"}
