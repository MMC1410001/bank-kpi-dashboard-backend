"""
Read-only MSSQL access for the API. Queries ONLY the KPI view, never the daily
table (least privilege). Uses this repo's own app.config — a SELECT-only login
in production, independent of the ingestion pipeline's write login.

Connections are pooled; see the pool section below.
"""
from __future__ import annotations

import contextlib
import logging
import os
import re
import threading
import time

import pyodbc

from .. import config as app_config
from ..config import build_connection_string

# An object name cannot be a query parameter, so the view name is interpolated.
# It comes from server-side config, never a request, but is validated anyway so
# a malformed value fails loudly instead of becoming injected SQL.
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")


def kpi_view_name() -> str:
    """The validated name of the KPI view (`name` or `schema.name`)."""
    name = app_config.KPI_VIEW_NAME
    if not _IDENTIFIER_RE.match(name or ""):
        raise ValueError(
            f"KPI_VIEW_NAME is not a valid SQL identifier: {name!r}. "
            "Expected 'view' or 'schema.view'."
        )
    return name

logger = logging.getLogger(__name__)

# Timeouts (seconds). Never trip in normal operation — every query is a single
# indexed row lookup. Their job is to fail fast when the DB is unreachable or
# locked, since a hung request holds a threadpool thread and enough of them
# freeze the API. 0 means no limit in pyodbc, so both default non-zero.
CONNECT_TIMEOUT = int(os.environ.get("DB_CONNECT_TIMEOUT_SECONDS") or 5)
QUERY_TIMEOUT = int(os.environ.get("DB_QUERY_TIMEOUT_SECONDS") or 30)


# --- Connection pool -------------------------------------------------------
# Opening a connection per request costs a TCP + TLS + auth handshake (~20-50ms),
# far more than the query. At a spike (many employees opening the dashboard just
# after the daily refresh) that becomes a connection storm on a shared server.
#
# POOL_MAX_SIZE is PER WORKER: total connections = size x workers. Agree the
# ceiling with the client's DBA. A pool larger than the threadpool (main.py) is
# wasted — a blocking driver can only use as many connections as it has threads.
POOL_MAX_SIZE = int(os.environ.get("DB_POOL_MAX_SIZE") or 10)

# Wait for a free connection before giving up, so overload returns a prompt 503
# rather than hanging until an upstream timeout kills the request.
POOL_ACQUIRE_TIMEOUT = int(os.environ.get("DB_POOL_ACQUIRE_TIMEOUT_SECONDS") or 10)

# Recycle after this long, guarding against connections a firewall, LB or SQL
# Server silently dropped while idle.
POOL_MAX_AGE_SECONDS = int(os.environ.get("DB_POOL_MAX_AGE_SECONDS") or 1800)

# pyodbc's own pooling interacts badly with an explicit pool; manage lifetimes
# here so recycling and health checks are predictable.
pyodbc.pooling = False

_pool: list[tuple[pyodbc.Connection, float]] = []   # (connection, created_at)
_pool_lock = threading.Lock()
_leased = 0                                          # connections currently out
_leased_cv = threading.Condition(_pool_lock)


def _new_connection() -> pyodbc.Connection:
    """Establish one connection, with bounded connect and query timeouts."""
    try:
        conn = pyodbc.connect(
            build_connection_string(),
            autocommit=True,
            timeout=CONNECT_TIMEOUT,
        )
    except pyodbc.Error as exc:
        # Log the CAUSE (SQLSTATE + driver message) but NEVER the connection
        # string — it can contain credentials. exc.args[0] is the SQLSTATE.
        logger.error(
            "Database connection failed (SQLSTATE %s): %s",
            exc.args[0] if exc.args else "?",
            exc.args[1] if len(exc.args) > 1 else exc,
        )
        raise
    # Per-query timeout; inherited by cursors created from this connection.
    conn.timeout = QUERY_TIMEOUT
    return conn


def _is_alive(conn: pyodbc.Connection) -> bool:
    """Cheap liveness probe. A pooled connection may have been dropped while
    idle (firewall/LB idle timeout, SQL Server restart), and reusing a dead one
    would surface as a confusing error inside a request."""
    try:
        conn.execute("SELECT 1").fetchone()
        return True
    except pyodbc.Error:
        return False


def _discard(conn: pyodbc.Connection) -> None:
    try:
        conn.close()
    except pyodbc.Error:
        pass


@contextlib.contextmanager
def connection():
    """
    Borrow a pooled connection for the duration of the block.

        with db.connection() as conn:
            ...

    The connection is returned to the pool on exit, or discarded if the block
    raised a database error (a connection whose statement failed may be in an
    unknown state, so it is not reused).
    """
    global _leased
    deadline = time.monotonic() + POOL_ACQUIRE_TIMEOUT
    conn: pyodbc.Connection | None = None

    with _leased_cv:
        while True:
            # Prefer an existing idle connection, discarding any that are too
            # old or have died while idle.
            while _pool:
                candidate, created = _pool.pop()
                if (time.monotonic() - created) > POOL_MAX_AGE_SECONDS or not _is_alive(candidate):
                    _discard(candidate)
                    continue
                conn = candidate
                break
            if conn is not None:
                _leased += 1
                break

            # No idle connection: create one if we are under the cap.
            if _leased < POOL_MAX_SIZE:
                _leased += 1
                break

            # At capacity — wait for another request to return one.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning(
                    "DB pool exhausted (%d in use, max %d); giving up after %ss",
                    _leased, POOL_MAX_SIZE, POOL_ACQUIRE_TIMEOUT,
                )
                raise TimeoutError("No database connection available.")
            _leased_cv.wait(timeout=remaining)

    created_at = time.monotonic()
    try:
        if conn is None:
            # Established OUTSIDE the lock: a slow handshake must not block
            # every other request trying to reach the pool.
            conn = _new_connection()
        yield conn
    except Exception:
        # A failed statement can leave the connection in an unknown state.
        _discard(conn) if conn is not None else None
        conn = None
        raise
    finally:
        with _leased_cv:
            _leased -= 1
            if conn is not None:
                _pool.append((conn, created_at))
            _leased_cv.notify()


def close_pool() -> None:
    """Close every idle pooled connection. Called at application shutdown so
    the process does not leave sockets open on SQL Server."""
    with _pool_lock:
        while _pool:
            _discard(_pool.pop()[0])
    logger.info("database connection pool closed")


def pool_stats() -> dict:
    """Snapshot for logging/health checks."""
    with _pool_lock:
        return {"idle": len(_pool), "in_use": _leased, "max": POOL_MAX_SIZE}


def rows_as_dicts(cursor: pyodbc.Cursor) -> list[dict]:
    """Turn a cursor's result set into a list of column-name-keyed dicts."""
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]
