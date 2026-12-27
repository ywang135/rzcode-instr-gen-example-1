"""M03 创建 charge_requests 与 dispatch_decisions 表及索引。"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_m03_requests_decisions"
down_revision = "0002_m02_sites_chargers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "charge_requests",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_no", sa.String(36), nullable=False),
        sa.Column(
            "site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("owner_ref", sa.String(40), nullable=False),
        sa.Column(
            "charger_id",
            sa.Integer(),
            sa.ForeignKey("chargers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("target_kwh", sa.Numeric(8, 3), nullable=False),
        sa.Column("urgent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("urgent_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("queue_position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'approved', 'charging', 'completed', 'cancelled')",
            name="ck_requests_status",
        ),
        sa.UniqueConstraint("request_no", name="uq_requests_request_no"),
    )
    # 排队看板按站点与状态顺序检索，幂等键与站点组合防重复受理
    op.create_index(
        "ix_requests_site_status_pos", "charge_requests", ["site_id", "status", "queue_position"]
    )
    op.create_index(
        "uq_requests_site_idem", "charge_requests", ["site_id", "idempotency_key"], unique=True
    )
    op.create_table(
        "dispatch_decisions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("snapshot_version", sa.Integer(), nullable=False),
        sa.Column(
            "request_id",
            sa.Integer(),
            sa.ForeignKey("charge_requests.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("quota_kw", sa.Numeric(6, 2), nullable=False),
        sa.Column("score", sa.Numeric(8, 4), nullable=False),
        sa.Column("reason_json", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_decisions_site_time", "dispatch_decisions", ["site_id", "created_at"])


def downgrade() -> None:
    # 决策表依赖请求表，回滚先删子表再删父表
    op.drop_index("ix_decisions_site_time", table_name="dispatch_decisions")
    op.drop_table("dispatch_decisions")
    op.drop_index("uq_requests_site_idem", table_name="charge_requests")
    op.drop_index("ix_requests_site_status_pos", table_name="charge_requests")
    op.drop_table("charge_requests")
