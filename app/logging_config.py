"""
Console-only logging (no files): stdout is the right destination for a web
service, and a container platform captures it. Level is env-driven (LOG_LEVEL).

Call setup_logging() once at startup; elsewhere just use
logging.getLogger(__name__). This is application logging on top of uvicorn's
own access log, so a 503 comes with a line explaining why.
"""
from __future__ import annotations

import logging
import os
import sys

# One readable line per record: time, level, which module, message.
_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False


def setup_logging() -> None:
    """Configure root logging to the console. Idempotent (safe to call once)."""
    global _configured
    if _configured:
        return

    level_name = (os.environ.get("LOG_LEVEL") or "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT))

    root = logging.getLogger()
    root.setLevel(level)
    # Avoid duplicate handlers if something (e.g. uvicorn --reload) re-imports.
    root.handlers.clear()
    root.addHandler(handler)

    _configured = True
    logging.getLogger(__name__).info("Logging configured at level %s", level_name)
