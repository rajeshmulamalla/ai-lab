"""Guard: startup enrollment + background heartbeat thread.

Reliability contract: the guard must never crash or block the host
application. Every control-plane interaction is best-effort — failures are
logged and retried on the next heartbeat cycle.
"""

from __future__ import annotations

import logging
import os
import platform
import socket
import threading
from datetime import datetime, timezone

from ._client import ControlPlaneClient
from ._sbom import build_sbom
from ._telemetry import HeartbeatPayload, assert_allowlisted

logger = logging.getLogger("ai_lab_guard")

DEFAULT_CONTROL_PLANE_URL = "https://control-plane:8443"
DEFAULT_APP_NAME = "rag-chatbot"
HEARTBEAT_INTERVAL_SECONDS = 30


def _collect(host_id: str, workload_id: str, sbom_digest: str) -> HeartbeatPayload:
    payload = HeartbeatPayload(
        host_id=host_id,
        hostname=socket.gethostname(),
        kernel_version=platform.release(),
        python_version=platform.python_version(),
        pid=os.getpid(),
        workload_id=workload_id,
        sbom_digest=sbom_digest,
        ts=datetime.now(timezone.utc).isoformat(),
    )
    assert_allowlisted(payload.model_dump())  # guardrail: allowlisted keys only
    return payload


class Guard:
    """Attach to a FastAPI/ASGI app via ai_lab_guard.install(app)."""

    def __init__(
        self,
        base_url: str,
        cert: str | None,
        key: str | None,
        ca: str | None,
        host_id: str,
        workload_id: str,
        app_name: str = DEFAULT_APP_NAME,
        interval_seconds: float = HEARTBEAT_INTERVAL_SECONDS,
    ):
        self.client = ControlPlaneClient(base_url, cert, key, ca)
        self.host_id = host_id
        self.workload_id = workload_id
        self.app_name = app_name
        self.interval_seconds = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @classmethod
    def from_env(cls) -> "Guard":
        return cls(
            base_url=os.getenv("AI_LAB_CONTROL_PLANE_URL", DEFAULT_CONTROL_PLANE_URL),
            cert=os.getenv("AI_LAB_GUARD_CERT"),
            key=os.getenv("AI_LAB_GUARD_KEY"),
            ca=os.getenv("AI_LAB_GUARD_CA"),
            host_id=os.getenv("AI_LAB_GUARD_HOST_ID", socket.gethostname()),
            workload_id=os.getenv("AI_LAB_GUARD_WORKLOAD_ID", DEFAULT_APP_NAME),
            app_name=os.getenv("AI_LAB_GUARD_APP_NAME", DEFAULT_APP_NAME),
        )

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        sbom, digest = build_sbom()
        payload = _collect(self.host_id, self.workload_id, digest)
        try:
            self.client.enroll(payload)
            self.client.register_workload(payload, sbom, self.app_name)
            logger.info(
                "guard: enrolled %s (workload=%s, sbom_digest=%s...)",
                self.host_id,
                self.workload_id,
                digest[:12],
            )
        except Exception:
            logger.exception("guard: initial registration failed; will retry via heartbeats")
        self._thread = threading.Thread(
            target=self._loop, name="ai-lab-guard-heartbeat", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join(timeout=self.interval_seconds + 5)
        self.client.close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(self.interval_seconds)
            if self._stop.is_set():
                break
            try:
                _, digest = build_sbom()
                self.client.heartbeat(_collect(self.host_id, self.workload_id, digest))
            except Exception:
                logger.exception("guard: heartbeat failed; retrying next cycle")
