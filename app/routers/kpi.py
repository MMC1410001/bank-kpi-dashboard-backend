"""
KPI read-only endpoints. Responses are shaped by schemas.py, which omits the
passthrough/audit columns so they cannot reach the UI.

GET /api/kpi/me takes the employee code from the verified session ONLY — never
the path, query string or a header. That is what closes the IDOR, so there is
deliberately no /api/kpi/{ecode} route and no roster endpoint. Do not add
either back.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..auth import session as session_mod
from ..data import repository
from ..schemas import KpiLatest, ModuleSettings
from ..settings_data import MODULE_SETTINGS
from . import structure

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["kpi"])


def _kpi_or_404(ecode: str) -> KpiLatest:
    row = repository.get_latest_kpi(ecode)
    if row is None:
        logger.info("No KPI record found for ecode %r -> 404", ecode)
        # Generic: echoing the code back would confirm which codes exist.
        raise HTTPException(status_code=404, detail="No incentive record found.")
    # response_model strips undeclared fields, so audit columns cannot leak.
    return KpiLatest(**row)


@router.get("/kpi/me", response_model=KpiLatest)
def get_my_kpi(request: Request) -> KpiLatest:
    """The signed-in employee's own KPI record.

    The employee code comes from the verified session cookie — never the path,
    query string or a header — so a caller cannot request another employee.
    """
    try:
        ecode = session_mod.read_session_ecode(request)
    except session_mod.SessionError as exc:
        logger.info("unauthenticated /api/kpi/me: %s", exc)
        raise HTTPException(status_code=401, detail="Not signed in.") from exc
    return _kpi_or_404(ecode)


@router.get("/settings", response_model=ModuleSettings)
def get_settings() -> ModuleSettings:
    """Display text/labels. Non-personal, so served unauthenticated.

    pdf_is_new is computed rather than taken from settings_data: it reflects how
    recently the incentive-structure PDF was replaced (see structure.pdf_is_new).
    """
    return ModuleSettings(**{**MODULE_SETTINGS, "pdf_is_new": structure.pdf_is_new()})
