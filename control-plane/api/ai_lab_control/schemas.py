"""Pydantic request/response models for the /v1 fleet surface."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EnrollRequest(BaseModel):
    host_id: str = Field(min_length=1, max_length=255)
    hostname: str = ""
    kernel_version: str = ""
    btf_supported: bool = False
    python_version: str = ""


class WorkloadHeartbeat(BaseModel):
    """Optional workload facts a heartbeat may refresh (digest-only; the full
    SBOM is uploaded once via /v1/workloads/register)."""

    workload_id: str
    pid: int = 0
    sbom_digest: str = ""


class HeartbeatRequest(BaseModel):
    host_id: str = Field(min_length=1, max_length=255)
    hostname: str = ""
    kernel_version: str = ""
    btf_supported: bool | None = None
    python_version: str = ""
    workload: WorkloadHeartbeat | None = None


class WorkloadRegisterRequest(BaseModel):
    host_id: str = Field(min_length=1, max_length=255)
    workload_id: str = Field(min_length=1, max_length=255)
    runtime: str = "python"
    app_name: str = ""
    app_version: str = ""
    pid: int = 0
    sbom_digest: str = ""
    sbom_json: dict[str, Any] | None = None


class WorkloadResponse(BaseModel):
    workload_id: str
    runtime: str
    app_name: str
    app_version: str
    pid: int
    sbom_digest: str
    status: str
    last_seen: datetime


class NodeResponse(BaseModel):
    host_id: str
    hostname: str
    kernel_version: str
    btf_supported: bool
    python_version: str
    status: str
    last_seen: datetime
    workloads: list[WorkloadResponse]


class InventoryResponse(BaseModel):
    nodes: list[NodeResponse]
