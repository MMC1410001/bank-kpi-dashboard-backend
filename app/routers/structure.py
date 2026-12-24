"""
Serves the actual incentive-structure PDF. The client's ESS app enforces
download and screenshot restrictions itself (a browser cannot) and identifies
the file by its exact name, so our job is to return the correct PDF only.

The filename is a hardcoded contract — the ESS app's download restriction keys
on it. If the file is missing or renamed we serve NOTHING rather than fall back.
To publish a new version, replace the file keeping the exact same name.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/incentive-structure", tags=["incentive-structure"])

# EXACT required filename — the client's app restricts download by this name.
# Hardcoded on purpose; treated as a contract, not a configurable value.
_PDF_FILENAME = "ipro_Incentive Structure.pdf"

# Server-side asset directory. The file MUST be present here under the exact
# name above.
_ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets"
_PDF_PATH = _ASSETS_DIR / _PDF_FILENAME

# How long the "NEW" badge stays on after the PDF changes. 0 disables it.
PDF_NEW_FOR_DAYS = int(os.environ.get("PDF_NEW_FOR_DAYS") or 7)


def pdf_is_new() -> bool:
    """True while the PDF's modification time is within PDF_NEW_FOR_DAYS.

    Replacing the file restamps its mtime, so the badge turns itself on and then
    lapses without any scheduled job.

    CAVEAT: mtime tracks when the file was last WRITTEN, not when the document
    was published. A `git pull`, a copy to a new server, or a restore all
    restamp it, so a fresh deployment shows NEW for a document that has not
    changed. Set PDF_NEW_FOR_DAYS=0 to suppress it, or swap this for an explicit
    published-on date if that becomes a nuisance.
    """
    if PDF_NEW_FOR_DAYS <= 0:
        return False
    try:
        age_days = (time.time() - _PDF_PATH.stat().st_mtime) / 86400
    except OSError:
        # Missing/unreadable file: the link itself already 503s, so do not also
        # advertise it as new.
        return False
    return age_days < PDF_NEW_FOR_DAYS


class StructureMeta(BaseModel):
    filename: str


def _resolve_pdf() -> Path:
    """Path to the PDF, or 503 if the exact required file is absent.

    Strict by design: a mismatch is an operational error to surface, because the
    ESS app's download restriction depends on this precise name.
    """
    path = _ASSETS_DIR / _PDF_FILENAME
    if not path.is_file():
        # Log what was actually found so the 503 is diagnosable.
        try:
            present = [p.name for p in _ASSETS_DIR.glob("*.pdf")]
        except OSError:
            present = ["<assets dir unreadable>"]
        logger.warning(
            "Incentive structure PDF not found. Expected exactly %r in %s; "
            "PDF files present: %s",
            _PDF_FILENAME, _ASSETS_DIR, present,
        )
        raise HTTPException(
            status_code=503,
            detail=(
                f"Incentive structure document is not available. Expected exactly "
                f"'{_PDF_FILENAME}' in the assets directory."
            ),
        )
    # Guards against a case-insensitive filesystem resolving a different case.
    if path.name != _PDF_FILENAME:
        logger.warning(
            "Incentive structure filename case mismatch: resolved %r, required %r",
            path.name, _PDF_FILENAME,
        )
        raise HTTPException(
            status_code=503,
            detail="Incentive structure document filename does not match the required name.",
        )
    return path


@router.get("/meta", response_model=StructureMeta)
def get_meta() -> StructureMeta:
    """Report the (verified) document filename for the client app."""
    path = _resolve_pdf()
    return StructureMeta(filename=path.name)


@router.get("/file")
def get_pdf() -> Response:
    """Return the PDF, inline with the exact filename in Content-Disposition so
    the ESS app can apply its name-based download restriction."""
    path = _resolve_pdf()
    try:
        data = path.read_bytes()
    except OSError as exc:
        logger.error("Failed to read incentive structure PDF at %s: %s", path, exc, exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Incentive structure document cannot be read.",
        ) from exc
    logger.debug("Served incentive structure PDF (%d bytes)", len(data))

    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            # The ESS app keys its download restriction on this exact name.
            "Content-Disposition": f'inline; filename="{_PDF_FILENAME}"',
            "Cache-Control": "private, no-store",
        },
    )
