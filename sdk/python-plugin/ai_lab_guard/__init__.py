"""ai_lab_guard — Phase 1 SDK for the Patchless Mitigation Platform.

Activates only when the AI_LAB_GUARD environment variable is set (the
production chatbot never sets it). Phase 1 behavior: build a CycloneDX-lite
SBOM of the running process's installed distributions, register the workload
with the control plane over mTLS, and send allowlisted 30 s heartbeats.

Privacy guardrail: telemetry is a fixed field set. No prompts, user inputs,
payloads, environment contents, or request data are ever transmitted.
"""

from __future__ import annotations

import os
from typing import Any

from .guard import Guard

__all__ = ["Guard", "install", "enabled"]


def enabled() -> bool:
    return bool(os.getenv("AI_LAB_GUARD"))


def install(app: Any) -> Guard | None:
    """Attach guard startup/shutdown handlers to a FastAPI app.

    Returns the Guard instance (or None when disabled), so callers managing
    their own lifecycle can stop it explicitly.
    """
    if not enabled():
        return None
    guard = Guard.from_env()
    app.add_event_handler("startup", guard.start)
    app.add_event_handler("shutdown", guard.stop)
    return guard
