"""Fleet endpoints: enroll, heartbeats, workload registration, inventory.

All writes are idempotent upserts keyed by host_id / workload_id, so agents
can safely retry after network blips.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import ONLINE_WINDOW_SECONDS
from ..db import get_session
from ..models import AuditLog, Node, Workload, utcnow
from ..mtls import client_fingerprint
from ..schemas import (
    EnrollRequest,
    HeartbeatRequest,
    InventoryResponse,
    NodeResponse,
    WorkloadRegisterRequest,
    WorkloadResponse,
)

router = APIRouter(prefix="/v1")


def _audit(session: Session, actor: str, event: str, detail: dict) -> None:
    session.add(AuditLog(actor=actor, event=event, detail_json=json.dumps(detail)))


def _get_node(session: Session, host_id: str) -> Node | None:
    return session.scalar(select(Node).where(Node.host_id == host_id))


def _upsert_node(session: Session, req: EnrollRequest, fingerprint: str) -> Node:
    node = _get_node(session, req.host_id)
    if node is None:
        node = Node(host_id=req.host_id)
        session.add(node)
        _audit(session, req.host_id, "node.enrolled", {"host_id": req.host_id})
    node.hostname = req.hostname or node.hostname
    node.kernel_version = req.kernel_version or node.kernel_version
    node.python_version = req.python_version or node.python_version
    if req.btf_supported is not None and req.btf_supported:
        node.btf_supported = True  # sticky: once reported, keep it true
    if fingerprint:
        node.mtls_fingerprint = fingerprint
    node.last_seen = utcnow()
    return node


@router.post("/enroll", status_code=201)
def enroll(
    req: EnrollRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> NodeResponse:
    node = _upsert_node(session, req, client_fingerprint(request))
    session.flush()
    return _node_response(node)


@router.post("/heartbeats")
def heartbeat(
    req: HeartbeatRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    node = _get_node(session, req.host_id)
    if node is None:
        # Agents may heartbeat before their enroll landed (restarts) —
        # synthesize the node from heartbeat facts.
        node = Node(host_id=req.host_id)
        session.add(node)
    node.hostname = req.hostname or node.hostname
    node.kernel_version = req.kernel_version or node.kernel_version
    node.python_version = req.python_version or node.python_version
    if req.btf_supported is not None:
        node.btf_supported = req.btf_supported
    node.last_seen = utcnow()

    if req.workload is not None:
        wl = session.scalar(
            select(Workload).where(Workload.workload_id == req.workload.workload_id)
        )
        if wl is None:
            # Heartbeats are often a workload's first contact after a restart;
            # create the workload record here so an earlier registration
            # failure (e.g. control plane briefly down) doesn't strand it.
            wl = Workload(workload_id=req.workload.workload_id)
            session.add(wl)
            _audit(
                session,
                req.host_id,
                "workload.registered_via_heartbeat",
                {"workload_id": req.workload.workload_id},
            )
        wl.node_id = node.id
        wl.pid = req.workload.pid or wl.pid
        if req.workload.sbom_digest:
            wl.sbom_digest = req.workload.sbom_digest
        wl.last_seen = utcnow()
    session.flush()
    return {"status": "ok"}


@router.post("/workloads/register", status_code=201)
def register_workload(
    req: WorkloadRegisterRequest,
    session: Session = Depends(get_session),
) -> WorkloadResponse:
    node = _get_node(session, req.host_id)
    if node is None:
        node = Node(host_id=req.host_id)
        session.add(node)
        node.last_seen = utcnow()

    wl = session.scalar(select(Workload).where(Workload.workload_id == req.workload_id))
    if wl is None:
        wl = Workload(workload_id=req.workload_id)
        session.add(wl)
        _audit(
            session,
            req.host_id,
            "workload.registered",
            {"workload_id": req.workload_id, "app_name": req.app_name},
        )
    wl.node_id = node.id
    wl.runtime = req.runtime or wl.runtime
    wl.app_name = req.app_name or wl.app_name
    wl.app_version = req.app_version or wl.app_version
    wl.pid = req.pid or wl.pid
    if req.sbom_digest:
        wl.sbom_digest = req.sbom_digest
    if req.sbom_json is not None:
        wl.sbom_json = json.dumps(req.sbom_json)
    wl.last_seen = utcnow()
    session.flush()
    return _workload_response(wl)


@router.get("/inventory")
def inventory(session: Session = Depends(get_session)) -> InventoryResponse:
    nodes = session.scalars(select(Node).order_by(Node.host_id)).all()
    return InventoryResponse(
        nodes=[_node_response(n, with_workloads=True) for n in nodes]
    )


def _workload_status(wl: Workload) -> str:
    last = wl.last_seen
    if last is None:
        return "offline"
    if last.tzinfo is None:
        from datetime import timezone

        last = last.replace(tzinfo=timezone.utc)
    return "online" if (utcnow() - last).total_seconds() <= ONLINE_WINDOW_SECONDS else "offline"


def _workload_response(wl: Workload) -> WorkloadResponse:
    return WorkloadResponse(
        workload_id=wl.workload_id,
        runtime=wl.runtime,
        app_name=wl.app_name,
        app_version=wl.app_version,
        pid=wl.pid,
        sbom_digest=wl.sbom_digest,
        status=_workload_status(wl),
        last_seen=wl.last_seen,
    )


def _node_response(node: Node, with_workloads: bool = False) -> NodeResponse:
    return NodeResponse(
        host_id=node.host_id,
        hostname=node.hostname,
        kernel_version=node.kernel_version,
        btf_supported=node.btf_supported,
        python_version=node.python_version,
        status="online" if node.is_online(ONLINE_WINDOW_SECONDS) else "offline",
        last_seen=node.last_seen,
        workloads=[_workload_response(w) for w in node.workloads] if with_workloads else [],
    )
