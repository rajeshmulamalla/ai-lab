"""Allowlisted telemetry payload.

Guardrail: telemetry is a fixed field set — nothing beyond these keys may be
added without changing this file and updating the unit test next to it. This
is how we guarantee that no prompts, user inputs, or payloads ever leave the
process.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

ALLOWED_KEYS = frozenset(
    {
        "host_id",
        "hostname",
        "kernel_version",
        "python_version",
        "pid",
        "workload_id",
        "sbom_digest",
        "ts",
    }
)


@dataclass(frozen=True)
class HeartbeatPayload:
    host_id: str
    hostname: str
    kernel_version: str
    python_version: str
    pid: int
    workload_id: str
    sbom_digest: str
    ts: str

    def model_dump(self) -> dict:
        return {k: getattr(self, k) for k in sorted(f.name for f in fields(self))}


def assert_allowlisted(payload: dict) -> None:
    """Fail loudly if anything outside the allowlist leaks into telemetry."""
    leaked = set(payload) - ALLOWED_KEYS
    assert not leaked, f"disallowed telemetry keys leaked: {leaked}"
