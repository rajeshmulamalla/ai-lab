"""Phase 1 data model (nodes, workloads, profiles, deployments, audit_logs).

Profiles/deployments tables exist now so later phases migrate data, not
schema. audit_logs is append-only (no updates/deletes from application code).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Node(Base):
    """A host (Linux machine or app container) enrolled via mTLS."""

    __tablename__ = "nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hostname: Mapped[str] = mapped_column(String(255), default="")
    kernel_version: Mapped[str] = mapped_column(String(64), default="")
    btf_supported: Mapped[bool] = mapped_column(Boolean, default=False)
    python_version: Mapped[str] = mapped_column(String(32), default="")
    # SHA-256 fingerprint of the client certificate (best-effort; Phase 1
    # populates it when the ASGI transport exposes the peer certificate).
    mtls_fingerprint: Mapped[str] = mapped_column(String(128), default="")
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    workloads: Mapped[list["Workload"]] = relationship(
        back_populates="node", cascade="all, delete-orphan"
    )

    def is_online(self, window_seconds: int) -> bool:
        if self.last_seen is None:
            return False
        last = self.last_seen
        if last.tzinfo is None:  # sqlite loses tz in some paths
            last = last.replace(tzinfo=timezone.utc)
        return (utcnow() - last).total_seconds() <= window_seconds


class Workload(Base):
    """An application reporting through the ai_lab_guard SDK."""

    __tablename__ = "workloads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workload_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("nodes.id"), index=True)
    runtime: Mapped[str] = mapped_column(String(32), default="python")
    app_name: Mapped[str] = mapped_column(String(255), default="")
    app_version: Mapped[str] = mapped_column(String(64), default="")
    pid: Mapped[int] = mapped_column(Integer, default=0)
    sbom_digest: Mapped[str] = mapped_column(String(64), default="")
    sbom_json: Mapped[str] = mapped_column(Text, default="")  # CycloneDX-lite
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Reachability is scored in Phase 2; kept nullable until then.
    reachable_cves: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    node: Mapped[Node] = relationship(back_populates="workloads")


class Profile(Base):
    """Signed mitigation profile (schema only — Phase 3 populates it)."""

    __tablename__ = "profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    mode: Mapped[str] = mapped_column(String(16), default="audit")  # audit | enforce
    rules_json: Mapped[str] = mapped_column(Text, default="")
    ed25519_signature: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Deployment(Base):
    """Profile rollout state per node (schema only — Phase 3 populates it)."""

    __tablename__ = "deployments"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("nodes.id"), index=True)
    desired_version: Mapped[str] = mapped_column(String(64), default="")
    applied_version: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    error_code: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AuditLog(Base):
    """Append-only operational event log."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(255), default="")
    event: Mapped[str] = mapped_column(String(255), index=True)
    detail_json: Mapped[str] = mapped_column(Text, default="")
