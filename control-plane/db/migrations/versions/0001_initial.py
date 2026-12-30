"""Phase 1 initial schema: nodes, workloads, profiles, deployments, audit_logs

Revision ID: 0001
Revises:
Create Date: 2026-12-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nodes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("host_id", sa.String(255), nullable=False),
        sa.Column("hostname", sa.String(255), nullable=False, server_default=""),
        sa.Column("kernel_version", sa.String(64), nullable=False, server_default=""),
        sa.Column("btf_supported", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("python_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("mtls_fingerprint", sa.String(128), nullable=False, server_default=""),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_nodes_host_id", "nodes", ["host_id"], unique=True)

    op.create_table(
        "workloads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workload_id", sa.String(255), nullable=False),
        sa.Column("node_id", sa.Integer(), sa.ForeignKey("nodes.id"), nullable=False),
        sa.Column("runtime", sa.String(32), nullable=False, server_default="python"),
        sa.Column("app_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("app_version", sa.String(64), nullable=False, server_default=""),
        sa.Column("pid", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sbom_digest", sa.String(64), nullable=False, server_default=""),
        sa.Column("sbom_json", sa.Text(), nullable=False, server_default=""),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reachable_cves", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workloads_workload_id", "workloads", ["workload_id"], unique=True)
    op.create_index("ix_workloads_node_id", "workloads", ["node_id"])

    # Phase 3/4 tables — schema only until then.
    op.create_table(
        "profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False, server_default="audit"),
        sa.Column("rules_json", sa.Text(), nullable=False, server_default=""),
        sa.Column("ed25519_signature", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_profiles_version", "profiles", ["version"], unique=True)

    op.create_table(
        "deployments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("node_id", sa.Integer(), sa.ForeignKey("nodes.id"), nullable=False),
        sa.Column("desired_version", sa.String(64), nullable=False, server_default=""),
        sa.Column("applied_version", sa.String(64), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("error_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_deployments_node_id", "deployments", ["node_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(255), nullable=False, server_default=""),
        sa.Column("event", sa.String(255), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("ix_audit_logs_event", "audit_logs", ["event"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("deployments")
    op.drop_table("profiles")
    op.drop_index("ix_workloads_node_id", table_name="workloads")
    op.drop_index("ix_workloads_workload_id", table_name="workloads")
    op.drop_table("workloads")
    op.drop_index("ix_nodes_host_id", table_name="nodes")
    op.drop_table("nodes")
