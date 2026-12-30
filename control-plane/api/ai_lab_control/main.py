"""FastAPI application factory for the Phase 1 control plane."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from .routes import fleet

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ai_lab_control")

app = FastAPI(
    title="ai-lab control plane",
    version="0.1.0",
    description="Phase 1: central inventory (nodes, workloads, SBOM digests).",
)
app.include_router(fleet.router)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
