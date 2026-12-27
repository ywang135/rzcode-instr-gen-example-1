"""遥测消息、去重记录与运维工单模型。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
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

FAULT_LEVELS = ("low", "medium", "high")
ORDER_STATUSES = ("pending", "processing", "completed")
FAULT_LEVEL_CHECK = "fault_level IN (" + ", ".join(f"'{v}'" for v in FAULT_LEVELS) + ")"
ORDER_STATUS_CHECK = "status IN (" + ", ".join(f"'{v}'" for v in ORDER_STATUSES) + ")"


class TelemetryMessage(Base):
    __tablename__ = "telemetry_messages"
    # (device_id, message_id)唯一约束是弱网重复上报幂等入库的核心
    __table_args__ = (
        CheckConstraint("total_power_kw >= 0", name="ck_telemetry_total_power"),
        Index("uq_telemetry_device_message", "device_id", "message_id", unique=True),
        Index("ix_telemetry_site_received", "site_id", "received_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    message_id: Mapped[str] = mapped_column(String(64), nullable=False)
    firmware_version: Mapped[str] = mapped_column(String(32), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    site_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sites.id", ondelete="RESTRICT"), nullable=False
    )
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    total_power_kw: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False)
    protection_events_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SyncDedup(Base):
    # 去重表与主表分离，重复上报只更新计数，不产生历史遥测副本
    __tablename__ = "sync_dedup"
    __table_args__ = (
        Index("uq_sync_dedup_device_message", "device_id", "message_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(32), nullable=False)
    message_id: Mapped[str] = mapped_column(String(64), nullable=False)
    first_received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class MaintenanceOrder(Base):
    __tablename__ = "maintenance_orders"
    # 一条遥测只允许对应一条工单，自动生成与手动建单共用该约束
    __table_args__ = (
        CheckConstraint(FAULT_LEVEL_CHECK, name="ck_orders_fault_level"),
        CheckConstraint(ORDER_STATUS_CHECK, name="ck_orders_status"),
        Index("uq_orders_order_no", "order_no", unique=True),
        Index("uq_orders_telemetry", "telemetry_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(36), nullable=False)
    telemetry_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("telemetry_messages.id", ondelete="RESTRICT"), nullable=False
    )
    fault_level: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # 结论长度与界面输入框一致，长文本由日志与备份承载
    resolution: Mapped[str | None] = mapped_column(String(500), nullable=True)
    assignee: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
