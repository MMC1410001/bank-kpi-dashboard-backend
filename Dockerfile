# acmebank-kpi-backend — FastAPI read-only KPI API.
#
# Debian-slim base + Microsoft ODBC Driver 18 for SQL Server (pyodbc needs it).
# The DB target is NOT baked in — it comes from environment variables at RUN
# time (MSSQL_HOST etc.), so the SAME image runs against a local SQL Server, a
# dev server, or the client's hosted SQL Server. Only the env changes.

FROM python:3.11-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# --- Microsoft ODBC Driver 18 (msodbcsql18) ---------------------------------
# Follows Microsoft's documented install for Debian 12 (bookworm).
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl gnupg apt-transport-https ca-certificates \
 && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
 && curl -fsSL https://packages.microsoft.com/config/debian/12/prod.list > /etc/apt/sources.list.d/mssql-release.list \
 && sed -i 's|deb |deb [signed-by=/usr/share/keyrings/microsoft-prod.gpg] |' /etc/apt/sources.list.d/mssql-release.list \
 && apt-get update \
 && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 unixodbc \
 && apt-get purge -y --auto-remove curl gnupg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first (layer caching: deps change less often than code).
COPY requirements.txt .
RUN pip install -r requirements.txt

# App code + the served PDF asset.
COPY app ./app
COPY assets ./assets

# Non-root user (least privilege — the API needs no write access anywhere).
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000

# Bind 0.0.0.0 so the container is reachable from outside (NOT 127.0.0.1).
# The published host port + TLS termination are handled by compose / the
# reverse proxy in front, not here.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
