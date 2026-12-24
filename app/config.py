"""
MSSQL connection settings for the API's read-only data layer.

Deliberately NOT shared with the ingestion repo: the API uses a SELECT-only
login, ingestion an INSERT+UPDATE one. Separate code enforces that split at the
codebase boundary. All values are env-driven (repo-root `.env` in local dev).
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Repo root is two parents up from app/config.py (acmebank-kpi-backend/).
_REPO_ROOT = Path(__file__).resolve().parent.parent

# Local-dev convenience; does not override already-set environment variables.
load_dotenv(_REPO_ROOT / ".env")

# The only object this API queries. Configurable because the name differs per
# environment — the client asked for no separate schema, so their objects live in
# dbo with an `iprocesskpidashboard_` prefix. Interpolated into SQL (an object
# name cannot be a parameter) and validated as an identifier in data/db.py.
KPI_VIEW_NAME = (
    os.environ.get("KPI_VIEW_NAME") or "incentive_kpi.vw_employee_latest_kpi"
)

# MSSQL_PORT is opt-in: set it only when the instance listens on a fixed TCP
# port. Leave unset for a local default instance with only shared memory/named
# pipes. A named instance (host contains a backslash) ignores it and uses the
# SQL Browser service instead.
MSSQL_HOST = os.environ.get("MSSQL_HOST", "localhost")
MSSQL_PORT = os.environ.get("MSSQL_PORT")  # None unless explicitly set
MSSQL_DATABASE = os.environ.get("MSSQL_DATABASE", "incentive_kpi_db")
MSSQL_USER = os.environ.get("MSSQL_USER")
MSSQL_PASSWORD = os.environ.get("MSSQL_PASSWORD")
MSSQL_ODBC_DRIVER = os.environ.get("MSSQL_ODBC_DRIVER", "ODBC Driver 18 for SQL Server")

# Set explicitly, not left to the driver default: Driver 18 defaults to yes but
# Driver 17 to no, and a driver swap must not silently disable encryption.
MSSQL_ENCRYPT = os.environ.get("MSSQL_ENCRYPT", "yes")

# `yes` skips cert validation — fine for a local self-signed instance, but it
# still encrypts while remaining MITM-able. Production needs `no` + a CA cert.
MSSQL_TRUST_SERVER_CERTIFICATE = os.environ.get("MSSQL_TRUST_SERVER_CERTIFICATE", "yes")


def build_connection_string() -> str:
    """Build the ODBC connection string for the API's read-only login."""
    # Named instance: use as-is (SQL Browser resolves the port). Plain host:
    # append ",port" only if MSSQL_PORT is set.
    if "\\" in MSSQL_HOST or not MSSQL_PORT:
        server = MSSQL_HOST
    else:
        server = f"{MSSQL_HOST},{MSSQL_PORT}"
    base = (
        f"DRIVER={{{MSSQL_ODBC_DRIVER}}};"
        f"SERVER={server};"
        f"DATABASE={MSSQL_DATABASE};"
        f"Encrypt={MSSQL_ENCRYPT};"
        f"TrustServerCertificate={MSSQL_TRUST_SERVER_CERTIFICATE};"
    )
    if MSSQL_USER:
        return base + f"UID={MSSQL_USER};PWD={MSSQL_PASSWORD};"
    return base + "Trusted_Connection=yes;"
