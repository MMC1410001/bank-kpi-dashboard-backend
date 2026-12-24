# acmebank-kpi-backend

> **Sanitised reference implementation.** This is a public copy of a private client project. Client, product and people names, hosts, keys and all data are replaced with made-up values; no client data, screenshots or source files are included. Git history starts fresh.


FastAPI backend for the **ACMEBANK Incentive KPI Dashboard** — a read-only API that
serves one employee's latest incentive KPIs plus static display text. Part of the
AcmeHR platform (Acmetech Technologies).

Companion repos: [`acmebank-kpi-frontend`](../acmebank-kpi-frontend) (UI),
[`acmebank-kpi-ingestion`](../acmebank-kpi-ingestion) (daily data load into MSSQL).

## What it does / does NOT do
- **Reads only** `incentive_kpi.vw_employee_latest_kpi` (a view) — never the
  daily table directly. Least-privilege: give it a **SELECT-only** DB login.
- Computes **no** KPI values — it returns exactly what the view yields.
- Serves the incentive-structure **PDF** at `/api/incentive-structure/file`,
  verified against an exact hardcoded filename (`ipro_Incentive Structure.pdf`).
  The client's native ESS app enforces download/screenshot restriction; the
  backend just returns the correct, name-verified file (503 if missing/renamed).
- Does **no** file ingestion — that is the separate `acmebank-kpi-ingestion` repo,
  which runs on the DB server and populates the tables this API reads.

## Stack
- Python 3.11+, FastAPI, Uvicorn
- pyodbc → MSSQL (SQL Server); PyMuPDF for PDF→PNG rendering

## Prerequisites
- Python 3.11+
- ODBC Driver 18 for SQL Server
- A reachable MSSQL instance with the KPI schema applied (schema DDL lives in
  `acmebank-kpi-ingestion/db/incentive_kpi_schema_mssql.sql`)

## Setup
```bash
python -m venv .venv
.venv\Scripts\activate            # Windows;  source .venv/bin/activate on *nix
pip install -r requirements.txt
copy .env.example .env            # then edit connection settings
```

## Run (development)
```bash
uvicorn app.main:app --reload --port 8000
```
Interactive docs: http://127.0.0.1:8000/docs

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/employees` | Employee list (dev/demo picker; removed with real auth) |
| GET | `/api/kpi/{ecode}` | One employee's latest KPI row; 404 if none |
| GET | `/api/settings` | Static labels / disclaimer / footnote |
| GET | `/api/incentive-structure/meta` | Verified PDF filename |
| GET | `/api/incentive-structure/file` | The incentive-structure PDF (name-verified) |
| GET | `/health` | Liveness |

With an empty DB the endpoints return an empty list / 404 — load data via the
ingestion repo first.

## Run (production)
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Bind `0.0.0.0` in a container. Terminate TLS at a reverse proxy / load balancer;
the API must be reachable only over HTTPS (handles bank incentive data).

## Configuration (`.env` / real env vars)
| Var | Purpose | Default |
|---|---|---|
| `MSSQL_HOST` / `MSSQL_PORT` | DB host; port is opt-in | `localhost` / unset |
| `MSSQL_DATABASE` | database name | `incentive_kpi_db` |
| `MSSQL_USER` / `MSSQL_PASSWORD` | SQL login (blank = Windows/Trusted) | unset |
| `MSSQL_ODBC_DRIVER` | ODBC driver name | `ODBC Driver 18 for SQL Server` |
| `MSSQL_TRUST_SERVER_CERTIFICATE` | `no` in prod with a trusted cert | `yes` |
| `CORS_ALLOWED_ORIGINS` | comma-separated exact frontend origins (no `*`) | dev Vite origins |
| `DB_CONNECT_TIMEOUT_SECONDS` | connect timeout | `5` |
| `DB_QUERY_TIMEOUT_SECONDS` | per-query timeout | `30` |
| `LOG_LEVEL` | app log level (DEBUG/INFO/WARNING/ERROR/CRITICAL) | `INFO` |

See `.env.example` for full notes.

## Logging
Uses the Python stdlib `logging` module, configured once at startup in
`app/logging_config.py`. **Console-only** — logs go to stdout (shown in the
terminal locally; captured by the container/orchestrator in prod). No log files.
- Level is env-driven via `LOG_LEVEL` (default `INFO`).
- Each module gets `logging.getLogger(__name__)`; format is
  `time LEVEL module | message`.
- Meaningful lines at the decision points: DB connection failures (with SQLSTATE,
  never the connection string), unknown-ecode 404s, the structure-PDF
  filename-mismatch WARNING (shows what file was found vs. required), and a
  global handler that logs any unhandled exception with a traceback while
  returning a generic 500 (never leaks internals to the client).
- This is separate from uvicorn's access log (the `GET ... 200/503` lines);
  the app log explains the *why* behind a status.

## Key constraints
- **Display only** — no KPI is computed/derived; values are echoed as stored.
- `app/data/repository.py` queries ONLY the view, never `iprocess_daily_kpi`.
- `gate_slab_cat_ach` / `target_value` are absent from `app/schemas.py` — they
  can never reach the UI.
- Disclaimer/footnote/labels come from `app/settings_data.py`, not hardcoded.
- `samples/mock_kpi.py` is reference-only sample data — not imported by the API.

## Security
Read-only, GET-only, exact-origin CORS, DB connect/query timeouts, SELECT-only
login. Run a security review before committing backend changes (handles employee
incentive data end to end).
