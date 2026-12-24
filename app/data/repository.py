"""
Data access for the read-only KPI screen. Queries ONLY the KPI view, never the
daily table (least privilege). No KPI value is computed here — rows are returned
exactly as the view yields them. Dict shapes match schemas.py field-for-field.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date, datetime
from decimal import Decimal

from . import db

logger = logging.getLogger(__name__)


def _to_kpi(row: dict) -> dict:
    """Normalize pyodbc's driver types (Decimal, datetime, bit) to the
    JSON/Pydantic-friendly types the schema declares."""
    def as_date(value):
        if isinstance(value, datetime):
            return value.date()
        return value  # already a date

    def as_float(value):
        return float(value) if isinstance(value, Decimal) else value

    def as_opt_int(value):
        return int(value) if value is not None else None

    return {
        "ecode": row["ecode"],
        "employee_name": row["employee_name"],
        "cycle_start_date": as_date(row["cycle_start_date"]),
        "cycle_end_date": as_date(row["cycle_end_date"]),
        "updated_date": as_date(row["updated_date"]),
        "insta_count": int(row["insta_count"]),
        "bl_non_doctor_count": int(row["bl_non_doctor_count"]),
        "disbursement_count": int(row["disbursement_count"]),
        "disbursement_value_lakhs": as_float(row["disbursement_value_lakhs"]),
        "wirr_pct": as_float(row["wirr_pct"]),
        "incentive_per_lakh": int(row["incentive_per_lakh"]),
        "incentive_accrued": as_float(row["incentive_accrued"]),
        "is_incentive_eligible": bool(row["is_incentive_eligible"]),
        "eligibility_criteria_cases": as_opt_int(row["eligibility_criteria_cases"]),
        "eligibility_criteria_lakhs": as_opt_int(row["eligibility_criteria_lakhs"]),
    }


# --- Per-employee cache ----------------------------------------------------
# KPI data changes at most once a day, yet the load peak arrives right after
# that refresh — so a short TTL removes most DB work exactly when it matters.
#
# TTL is deliberately short: a same-day correction must appear promptly and
# "Updated as of" must not go stale. 0 disables. Per worker process, which is
# fine as a miss just reads the DB. Keyed by ecode and holding only that
# employee's row, so it can never serve one employee another's data.
CACHE_TTL_SECONDS = int(os.environ.get("DB_CACHE_TTL_SECONDS") or 60)
_CACHE_MAX_ENTRIES = int(os.environ.get("DB_CACHE_MAX_ENTRIES") or 5000)

_kpi_cache: dict[str, tuple[float, dict | None]] = {}
_cache_lock = threading.Lock()


def _cache_get(ecode: str):
    """Return (hit, value). `value` may legitimately be None (no KPI row)."""
    if CACHE_TTL_SECONDS <= 0:
        return False, None
    with _cache_lock:
        entry = _kpi_cache.get(ecode)
        if entry and entry[0] > time.monotonic():
            return True, entry[1]
        if entry:
            _kpi_cache.pop(ecode, None)   # expired
    return False, None


def _cache_put(ecode: str, value: dict | None) -> None:
    if CACHE_TTL_SECONDS <= 0:
        return
    with _cache_lock:
        # Bounded so a flood of unknown ecodes cannot grow it without limit.
        # Clearing all is fine: entries are cheap to refill.
        if len(_kpi_cache) >= _CACHE_MAX_ENTRIES:
            _kpi_cache.clear()
            logger.warning(
                "KPI cache exceeded %d entries and was cleared", _CACHE_MAX_ENTRIES
            )
        _kpi_cache[ecode] = (time.monotonic() + CACHE_TTL_SECONDS, value)


def clear_cache() -> None:
    """Drop all cached rows (used by tests, and available for ops)."""
    with _cache_lock:
        _kpi_cache.clear()


def get_latest_kpi(ecode: str) -> dict | None:
    """
    Newest KPI record for one employee, or None if the view has no row (unknown
    employee, or no daily data yet). Served from the cache when possible; a
    "no row" result is cached too, so repeated requests for an employee with no
    data do not keep hitting the database.
    """
    hit, cached = _cache_get(ecode)
    if hit:
        return cached

    with db.connection() as conn:
        cursor = conn.cursor()
        # View name from validated config; `ecode` stays a bound PARAMETER.
        cursor.execute(
            f"""
            SELECT ecode, employee_name, cycle_start_date, cycle_end_date, updated_date,
                   insta_count, bl_non_doctor_count, disbursement_count,
                   disbursement_value_lakhs, wirr_pct, incentive_per_lakh,
                   incentive_accrued, is_incentive_eligible,
                   eligibility_criteria_cases, eligibility_criteria_lakhs
            FROM {db.kpi_view_name()}
            WHERE ecode = ?
            """,
            ecode,
        )
        rows = db.rows_as_dicts(cursor)

    result = _to_kpi(rows[0]) if rows else None
    _cache_put(ecode, result)
    return result
