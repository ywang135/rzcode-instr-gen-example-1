"""M01 创建 users 表与角色约束。"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_m01_users"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("username", sa.String(32), nullable=False),
        sa.Column("password_hash", sa.String(128), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("owner_ref", sa.String(40), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "role IN ('property_admin', 'owner', 'ops_engineer')", name="ck_users_role"
        ),
    )
    op.create_index("uq_users_username", "users", ["username"], unique=True)
    op.create_index("uq_users_owner_ref", "users", ["owner_ref"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_owner_ref", table_name="users")
    op.drop_index("uq_users_username", table_name="users")
    op.drop_table("users")
