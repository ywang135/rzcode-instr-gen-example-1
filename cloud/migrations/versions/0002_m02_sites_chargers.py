"""M02 创建 sites 与 chargers 表及索引。"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_m02_sites_chargers"
down_revision = "0001_m01_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sites",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("transformer_limit_kw", sa.Numeric(8, 2), nullable=False),
        sa.Column("snapshot_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "transformer_limit_kw BETWEEN 30 AND 2000", name="ck_sites_transformer_limit"
        ),
    )
    op.create_index("uq_sites_code", "sites", ["code"], unique=True)
    op.create_table(
        "chargers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("rated_kw", sa.Numeric(6, 2), nullable=False),
        sa.Column("stage_constraint", sa.String(32), nullable=False, server_default="cc_cv"),
        sa.Column("status", sa.String(20), nullable=False, server_default="idle"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("rated_kw BETWEEN 3.5 AND 60", name="ck_chargers_rated_kw"),
        sa.CheckConstraint(
            "status IN ('idle', 'queued', 'charging', 'protected', 'locked')",
            name="ck_chargers_status",
        ),
        sa.CheckConstraint("stage_constraint IN ('cc_cv')", name="ck_chargers_stage_constraint"),
    )
    op.create_index("ix_chargers_site_id", "chargers", ["site_id"])
    op.create_index("uq_chargers_site_code", "chargers", ["site_id", "code"], unique=True)


def downgrade() -> None:
    # 按外键逆序回滚，先删子表 chargers 再删父表 sites
    op.drop_index("uq_chargers_site_code", table_name="chargers")
    op.drop_index("ix_chargers_site_id", table_name="chargers")
    op.drop_table("chargers")
    op.drop_index("uq_sites_code", table_name="sites")
    op.drop_table("sites")
