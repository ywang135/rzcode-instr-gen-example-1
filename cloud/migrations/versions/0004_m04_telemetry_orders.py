"""M04 创建遥测、去重与工单表及唯一约束。"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_m04_telemetry_orders"
down_revision = "0003_m03_requests_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 先建遥测主表再建依赖它的工单表，去重表独立建表不受外键顺序影响
    op.create_table(
        "telemetry_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(32), nullable=False),
        sa.Column("message_id", sa.String(64), nullable=False),
        sa.Column("firmware_version", sa.String(32), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("session_id", sa.String(36), nullable=True),
        sa.Column("total_power_kw", sa.Numeric(8, 2), nullable=False),
        sa.Column("protection_events_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("total_power_kw >= 0", name="ck_telemetry_total_power"),
    )
    op.create_index(
        "uq_telemetry_device_message",
        "telemetry_messages",
        ["device_id", "message_id"],
        unique=True,
    )
    op.create_index("ix_telemetry_site_received", "telemetry_messages", ["site_id", "received_at"])

    op.create_table(
        "sync_dedup",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("device_id", sa.String(32), nullable=False),
        sa.Column("message_id", sa.String(64), nullable=False),
        sa.Column(
            "first_received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "uq_sync_dedup_device_message", "sync_dedup", ["device_id", "message_id"], unique=True
    )

    op.create_table(
        "maintenance_orders",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_no", sa.String(36), nullable=False),
        sa.Column(
            "telemetry_id",
            sa.Integer(),
            sa.ForeignKey("telemetry_messages.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("fault_level", sa.String(12), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("resolution", sa.String(500), nullable=True),
        sa.Column("assignee", sa.String(32), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "fault_level IN ('low', 'medium', 'high')", name="ck_orders_fault_level"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed')", name="ck_orders_status"
        ),
    )
    op.create_index("uq_orders_order_no", "maintenance_orders", ["order_no"], unique=True)
    op.create_index("uq_orders_telemetry", "maintenance_orders", ["telemetry_id"], unique=True)


def downgrade() -> None:
    # 按外键逆序回滚：工单 -> 去重/遥测
    op.drop_index("uq_orders_telemetry", table_name="maintenance_orders")
    op.drop_index("uq_orders_order_no", table_name="maintenance_orders")
    op.drop_table("maintenance_orders")
    op.drop_index("uq_sync_dedup_device_message", table_name="sync_dedup")
    op.drop_table("sync_dedup")
    op.drop_index("ix_telemetry_site_received", table_name="telemetry_messages")
    op.drop_index("uq_telemetry_device_message", table_name="telemetry_messages")
    op.drop_table("telemetry_messages")
