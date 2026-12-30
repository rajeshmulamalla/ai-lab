"""Fleet API: enroll -> register -> heartbeat -> inventory round-trip."""

from __future__ import annotations

SBOM = {
    "bomFormat": "CycloneDX",
    "specVersion": "1.5",
    "components": [{"name": "six", "version": "1.16.0"}],
}


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_enroll_creates_online_node(client):
    resp = client.post(
        "/v1/enroll",
        json={
            "host_id": "host-lab-01",
            "hostname": "lab01",
            "kernel_version": "6.1.0",
            "btf_supported": True,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["host_id"] == "host-lab-01"
    assert body["status"] == "online"
    assert body["btf_supported"] is True

    inv = client.get("/v1/inventory").json()
    assert [n["host_id"] for n in inv["nodes"]] == ["host-lab-01"]


def test_enroll_is_idempotent(client):
    for _ in range(3):
        resp = client.post("/v1/enroll", json={"host_id": "host-idem"})
        assert resp.status_code == 201
    inv = client.get("/v1/inventory").json()
    idem = [n for n in inv["nodes"] if n["host_id"] == "host-idem"]
    assert len(idem) == 1


def test_workload_register_and_digest_flip(client):
    client.post("/v1/enroll", json={"host_id": "host-app"})
    resp = client.post(
        "/v1/workloads/register",
        json={
            "host_id": "host-app",
            "workload_id": "apps/rag-chatbot",
            "app_name": "rag-chatbot",
            "runtime": "python",
            "pid": 4242,
            "sbom_digest": "a" * 64,
            "sbom_json": SBOM,
        },
    )
    assert resp.status_code == 201
    assert resp.json()["sbom_digest"] == "a" * 64

    # a later heartbeat flips only the digest
    hb = client.post(
        "/v1/heartbeats",
        json={
            "host_id": "host-app",
            "workload": {"workload_id": "apps/rag-chatbot", "sbom_digest": "b" * 64},
        },
    )
    assert hb.status_code == 200

    inv = client.get("/v1/inventory").json()
    node = next(n for n in inv["nodes"] if n["host_id"] == "host-app")
    assert node["workloads"][0]["sbom_digest"] == "b" * 64
    assert node["workloads"][0]["status"] == "online"


def test_heartbeat_creates_missing_workload(client):
    """A heartbeat arriving before registration (e.g. control plane was down
    at startup) must materialize the workload record instead of dropping it."""
    client.post("/v1/enroll", json={"host_id": "host-hb-create"})
    hb = client.post(
        "/v1/heartbeats",
        json={
            "host_id": "host-hb-create",
            "workload": {"workload_id": "apps/late-workload", "sbom_digest": "c" * 64},
        },
    )
    assert hb.status_code == 200
    inv = client.get("/v1/inventory").json()
    node = next(n for n in inv["nodes"] if n["host_id"] == "host-hb-create")
    wls = {w["workload_id"]: w for w in node["workloads"]}
    assert "apps/late-workload" in wls
    assert wls["apps/late-workload"]["sbom_digest"] == "c" * 64
    assert wls["apps/late-workload"]["status"] == "online"


def test_heartbeat_synthesizes_unknown_node(client):
    """Agents may restart before their enroll landed — heartbeats must not 500."""
    resp = client.post("/v1/heartbeats", json={"host_id": "host-ghost"})
    assert resp.status_code == 200
    inv = client.get("/v1/inventory").json()
    assert any(n["host_id"] == "host-ghost" for n in inv["nodes"])


def test_audit_log_written_on_enroll(client):
    client.post("/v1/enroll", json={"host_id": "host-audit"})
    from ai_lab_control import db as db_mod
    from ai_lab_control.models import AuditLog
    from sqlalchemy import select

    with db_mod.SessionLocal() as s:
        events = s.scalars(select(AuditLog.event)).all()
    assert "node.enrolled" in events
