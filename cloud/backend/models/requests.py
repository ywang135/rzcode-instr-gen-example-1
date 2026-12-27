"""充电请求与配额决策留痕模型。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base

REQUEST_STATUS_VALUES = ("queued", "approved", "charging", "completed", "cancelled")
REQUEST_STATUS_CHECK = "status IN (" + ", ".join(f"'{v}'" for v in REQUEST_STATUS_VALUES) + ")"


class ChargeRequest(Base):
    # 业务记录不物理删除，取消与完工均通过status字段表达
    __tablename__ = "charge_requests"
    # 组合唯一索引保证同一站点内相同幂等键只受理一次
    __table_args__ = (
        CheckConstraint(REQUEST_STATUS_CHECK, name="ck_requests_status"),
        Index("ix_requests_site_status_pos", "site_id", "status", "queue_position"),
        Index("uq_requests_site_idem", "site_id", "idempotency_key", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_no: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    site_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
    )
    owner_ref: Mapped[str] = mapped_column(String(40), nullable=False)
    charger_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("chargers.id", ondelete="RESTRICT"), nullable=False
    )
    target_kwh: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    urgent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    urgent_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    queue_position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DispatchDecision(Base):
    # 每次受理、审批与重排各追加一条决策记录，历史理由不可覆盖
    __tablename__ = "dispatch_decisions"
    __table_args__ = (Index("ix_decisions_site_time", "site_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
    )
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("charge_requests.id", ondelete="RESTRICT"), nullable=False
    )
    quota_kw: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    reason_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
