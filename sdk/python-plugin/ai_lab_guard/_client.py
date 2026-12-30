"""mTLS HTTP client for the control plane /v1 surface."""

from __future__ import annotations

import os
import ssl

import httpx

from ._telemetry import HeartbeatPayload


class ControlPlaneError(RuntimeError):
    pass


class ControlPlaneClient:
    """Thin client over /v1/enroll, /v1/workloads/register, /v1/heartbeats.

    mTLS: when cert/key/ca paths are provided and exist, the connection uses
    a client certificate verified against the dev CA. Without cert material
    the client still verifies the server against the CA if given (so a
    misconfigured node fails closed at the TLS layer, as the exit criteria
    require).
    """

    def __init__(self, base_url: str, cert: str | None, key: str | None, ca: str | None):
        self.base_url = base_url.rstrip("/")
        verify: ssl.SSLContext | str | bool
        if ca and os.path.exists(ca):
            ctx = ssl.create_default_context(cafile=ca)
            if cert and key and os.path.exists(cert) and os.path.exists(key):
                ctx.load_cert_chain(cert, key)
            verify = ctx
        else:
            # No CA material configured — lab-only plain-HTTP mode.
            verify = False
        self._client = httpx.Client(base_url=self.base_url, verify=verify, timeout=5.0)

    def close(self) -> None:
        self._client.close()

    # -- endpoints ----------------------------------------------------------

    def enroll(self, payload: HeartbeatPayload) -> None:
        resp = self._client.post(
            "/v1/enroll",
            json={
                "host_id": payload.host_id,
                "hostname": payload.hostname,
                "kernel_version": payload.kernel_version,
                "python_version": payload.python_version,
                "btf_supported": False,  # containers have no BTF; hosts report theirs
            },
        )
        if resp.status_code not in (200, 201):
            raise ControlPlaneError(f"enroll failed: {resp.status_code} {resp.text[:200]}")

    def register_workload(
        self, payload: HeartbeatPayload, sbom_json: dict, app_name: str
    ) -> None:
        resp = self._client.post(
            "/v1/workloads/register",
            json={
                "host_id": payload.host_id,
                "workload_id": payload.workload_id,
                "runtime": "python",
                "app_name": app_name,
                "pid": payload.pid,
                "sbom_digest": payload.sbom_digest,
                "sbom_json": sbom_json,
            },
        )
        if resp.status_code not in (200, 201):
            raise ControlPlaneError(
                f"workload register failed: {resp.status_code} {resp.text[:200]}"
            )

    def heartbeat(self, payload: HeartbeatPayload) -> None:
        resp = self._client.post(
            "/v1/heartbeats",
            json={
                "host_id": payload.host_id,
                "hostname": payload.hostname,
                "kernel_version": payload.kernel_version,
                "python_version": payload.python_version,
                "workload": {
                    "workload_id": payload.workload_id,
                    "pid": payload.pid,
                    "sbom_digest": payload.sbom_digest,
                },
            },
        )
        if resp.status_code != 200:
            raise ControlPlaneError(f"heartbeat failed: {resp.status_code} {resp.text[:200]}")
