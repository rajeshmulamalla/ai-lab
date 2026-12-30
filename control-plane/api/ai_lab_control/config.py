"""Runtime settings, environment-driven (12-factor)."""

from __future__ import annotations

import os


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://ai_lab:ai_lab@localhost:5432/ai_lab"
)

# A node/workload counts as "online" if it heartbeated within this window.
ONLINE_WINDOW_SECONDS = _int_env("ONLINE_WINDOW_SECONDS", 90)

# uvicorn mTLS material (Phase 1 lab). When unset, the server runs plain HTTP
# (unit tests / local experimentation only) — compose always sets them.
SSL_CERTFILE = os.environ.get("SSL_CERTFILE", "")
SSL_KEYFILE = os.environ.get("SSL_KEYFILE", "")
SSL_CA_CERTS = os.environ.get("SSL_CA_CERTS", "")
