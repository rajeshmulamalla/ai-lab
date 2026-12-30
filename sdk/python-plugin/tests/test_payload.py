"""Telemetry privacy guardrail: HeartbeatPayload keys are exactly ALLOWED_KEYS."""

from __future__ import annotations

from datetime import datetime, timezone

from ai_lab_guard._telemetry import ALLOWED_KEYS, HeartbeatPayload, assert_allowlisted


def test_payload_keys_exactly_allowed():
    payload = HeartbeatPayload(
        host_id="host-01",
        hostname="lab01",
        kernel_version="6.1.0",
        python_version="3.11.18",
        pid=4242,
        workload_id="apps/rag-chatbot",
        sbom_digest="a" * 64,
        ts=datetime.now(timezone.utc).isoformat(),
    ).model_dump()
    assert set(payload) == ALLOWED_KEYS
    assert_allowlisted(payload)
