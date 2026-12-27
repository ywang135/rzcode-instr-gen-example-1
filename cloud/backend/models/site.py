"""站点与充电桩模型。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.constants import CHARGER_STATUS_VALUES, STAGE_CONSTRAINT_VALUES
from backend.database import Base
from backend.models.user import utc_now

# 约束文本由枚举值拼接，避免新增状态时模型与数据库各自维护一套字符串
CHARGER_STATUS_CHECK = "status IN (" + ", ".join(f"'{v}'" for v in CHARGER_STATUS_VALUES) + ")"
STAGE_CONSTRAINT_CHECK = (
    "stage_constraint IN (" + ", ".join(f"'{v}'" for v in STAGE_CONSTRAINT_VALUES) + ")"
)


class Site(Base):
    # snapshot_version 每次容量快照生效时自增，用于拒绝并发下的旧版本覆盖
    __tablename__ = "sites"
    # 数据库层兜底范围校验，防止绕过接口直接写入异常容量
    __table_args__ = (
        CheckConstraint(
            "transformer_limit_kw BETWEEN 30 AND 2000", name="ck_sites_transformer_limit"
        ),
        Index("uq_sites_code", "code", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(24), nullable=False)
    transformer_limit_kw: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=lambda: utc_now(),
    )


class Charger(Base):
    __tablename__ = "chargers"
    # 组合唯一索引保证桩编号在同一站点内不重复，不同站点可复用 A-01 之类的短编号
    # RESTRICT 阻止删除仍有关联桩的站点，避免历史遥测与请求失去归属
    __table_args__ = (
        CheckConstraint("rated_kw BETWEEN 3.5 AND 60", name="ck_chargers_rated_kw"),
        CheckConstraint(CHARGER_STATUS_CHECK, name="ck_chargers_status"),
        CheckConstraint(STAGE_CONSTRAINT_CHECK, name="ck_chargers_stage_constraint"),
        Index("ix_chargers_site_id", "site_id"),
        Index("uq_chargers_site_code", "site_id", "code", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(24), nullable=False)
    rated_kw: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    stage_constraint: Mapped[str] = mapped_column(String(32), nullable=False, default="cc_cv")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="idle")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=lambda: utc_now(),
    )
