"""遥测契约校验、幂等去重与运维工单处置接口。"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.audit import write_audit
from backend.constants import (
    DEFAULT_ORDER_ASSIGNEE,
    FAULT_LEVEL_ORDER,
    FAULT_LEVEL_VALUES,
    ORDER_STATUS_VALUES,
    ORDER_TRANSITIONS,
    PROTECTION_EVENT_TYPES,
    RESOLUTION_MAX_LENGTH,
    RESOLUTION_MIN_LENGTH,
    FaultLevel,
    OrderStatus,
)
from backend.deps import get_db, require_roles
from backend.models import MaintenanceOrder, Role, Site, SyncDedup, TelemetryMessage, User, utc_now

logger = logging.getLogger(__name__)

router = APIRouter(tags=["telemetry"])

# 监控台默认只取最近一屏，避免弱网环境下一次性拉取全部历史遥测
TELEMETRY_QUERY_LIMIT = 50
TELEMETRY_QUERY_MAX_LIMIT = 200
# 工单号带固定前缀，便于现场口头核对时区分请求编号与工单编号
ORDER_NO_PREFIX = "WO-"


class ProtectionEventPayload(BaseModel):
    level: str
    type: str


class TelemetryPayload(BaseModel):
    device_id: str = Field(min_length=1, max_length=32)
    message_id: str = Field(min_length=1, max_length=64)
    firmware_version: str = Field(min_length=1, max_length=32)
    sequence: int = Field(ge=0)
    site_code: str = Field(default="SITE-A", min_length=3, max_length=24)
    session_id: str | None = Field(default=None, max_length=36)
    total_power_kw: Decimal = Field(ge=0)
    protection_events: list[ProtectionEventPayload] = Field(default_factory=list)


class TelemetryIngestResponse(BaseModel):
    status: str
    device_id: str
    message_id: str
    duplicate_count: int
    telemetry_id: int | None = None
    order_no: str | None = None


class TelemetryResponse(BaseModel):
    id: int
    device_id: str
    message_id: str
    firmware_version: str
    sequence: int
    site_code: str
    session_id: str | None
    total_power_kw: Decimal
    protection_events: list[dict[str, Any]]
    received_at: datetime


class DedupResponse(BaseModel):
    device_id: str
    message_id: str
    duplicate_count: int
    first_received_at: datetime


class CreateOrderPayload(BaseModel):
    telemetry_id: int = Field(ge=1)


class UpdateOrderPayload(BaseModel):
    status: str
    resolution: str | None = Field(default=None, max_length=RESOLUTION_MAX_LENGTH)
    assignee: str | None = Field(default=None, max_length=32)


class OrderResponse(BaseModel):
    id: int
    order_no: str
    telemetry_id: int
    device_id: str
    message_id: str
    firmware_version: str
    fault_level: str
    status: str
    resolution: str | None
    assignee: str
    created_at: datetime


def _validate_events(events: list[ProtectionEventPayload]) -> list[dict[str, str]]:
    # 契约字段在入库前收敛为固定字典，避免固件新增字段时写进不可解析的事件串
    checked: list[dict[str, str]] = []
    for event in events:
        if event.level not in FAULT_LEVEL_VALUES or event.type not in PROTECTION_EVENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="保护事件等级或类型不在契约范围内",
            )
        checked.append({"level": event.level, "type": event.type})
    return checked


def _highest_level(events: list[dict[str, str]]) -> str:
    # 同一帧含多等级事件时按最高等级建单，低等级事件保留在遥测原文中
    return max(events, key=lambda item: FAULT_LEVEL_ORDER[item["level"]])["level"]


def _parse_events(raw: str) -> list[dict[str, str]]:
    try:
        # 事件串由服务端写入，仍需按外部输入处理以防手工修复数据带入非法结构
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        # 历史或损坏帧不得让监控台整页失败，降级为空事件并保留告警
        logger.warning("遥测保护事件JSON无法解析,raw_length=%d", len(raw))
        return []
    # 非数组结构视为损坏帧，返回空列表而不是把字典当作事件遍历
    return parsed if isinstance(parsed, list) else []


def _current_username(user: User) -> str:
    return user.username


def _order_no() -> str:
    return ORDER_NO_PREFIX + uuid4().hex[:20].upper()


def _create_order(db: Session, message: TelemetryMessage, level: str) -> str:
    # 自动建单与手动建单共用编号生成，唯一索引保证同一遥测只落一条工单
    number = _order_no()
    db.add(
        MaintenanceOrder(
            order_no=number,
            telemetry_id=message.id,
            fault_level=level,
            status=OrderStatus.PENDING.value,
            assignee=DEFAULT_ORDER_ASSIGNEE,
            created_at=utc_now(),
        )
    )
    return number


def _increment_duplicate(db: Session, device_id: str, message_id: str) -> int:
    record = db.query(SyncDedup).filter_by(device_id=device_id, message_id=message_id).first()
    if record is None:
        logger.error("去重记录缺失,device_id=%s,message_id=%s", device_id, message_id)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="遥测去重状态不一致")
    # 重复上报只累计次数，不触碰遥测主表与工单表
    record.duplicate_count += 1
    db.commit()
    return record.duplicate_count


def _store_first(
    db: Session, site: Site, payload: TelemetryPayload, events: list[dict[str, str]]
) -> tuple[int, str | None]:
    # 去重记录先落库再写遥测，保证并发下唯一约束先于业务写入生效
    db.add(SyncDedup(device_id=payload.device_id, message_id=payload.message_id, duplicate_count=0))
    db.flush()
    message = TelemetryMessage(
        device_id=payload.device_id,
        message_id=payload.message_id,
        firmware_version=payload.firmware_version,
        sequence=payload.sequence,
        site_id=site.id,
        session_id=payload.session_id,
        total_power_kw=payload.total_power_kw,
        protection_events_json=json.dumps(events, ensure_ascii=False, separators=(",", ":")),
        received_at=utc_now(),
    )
    db.add(message)
    db.flush()
    # 无保护事件的常规遥测不建单，避免运维台被无处置价值的记录填满
    number = _create_order(db, message, _highest_level(events)) if events else None
    db.commit()
    return message.id, number


def _telemetry_response(db: Session, message: TelemetryMessage) -> TelemetryResponse:
    site = db.get(Site, message.site_id)
    return TelemetryResponse(
        id=message.id,
        device_id=message.device_id,
        message_id=message.message_id,
        firmware_version=message.firmware_version,
        sequence=message.sequence,
        site_code=site.code if site is not None else "",
        session_id=message.session_id,
        total_power_kw=message.total_power_kw,
        protection_events=_parse_events(message.protection_events_json),
        received_at=message.received_at,
    )


def _order_response(db: Session, order: MaintenanceOrder) -> OrderResponse:
    message = db.get(TelemetryMessage, order.telemetry_id)
    return OrderResponse(
        id=order.id,
        order_no=order.order_no,
        telemetry_id=order.telemetry_id,
        device_id=message.device_id if message is not None else "",
        message_id=message.message_id if message is not None else "",
        firmware_version=message.firmware_version if message is not None else "",
        fault_level=order.fault_level,
        status=order.status,
        resolution=order.resolution,
        assignee=order.assignee,
        created_at=order.created_at,
    )


@router.post("/api/telemetry", response_model=TelemetryIngestResponse)
def ingest_telemetry(
    payload: TelemetryPayload, db: Session = Depends(get_db)
) -> TelemetryIngestResponse:
    # 设备只上报站点编号，落库前换算为外键，避免信任客户端传入的ID
    site = db.query(Site).filter_by(code=payload.site_code).first()
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="站点不存在")
    events = _validate_events(payload.protection_events)
    existing = (
        db.query(SyncDedup)
        .filter_by(device_id=payload.device_id, message_id=payload.message_id)
        .first()
    )
    # 已接收过的消息不重复解析事件，也不生成第二条工单
    if existing is not None:
        count = _increment_duplicate(db, payload.device_id, payload.message_id)
        logger.info(
            "遥测重复上报,device_id=%s,message_id=%s,duplicate_count=%d",
            payload.device_id,
            payload.message_id,
            count,
        )
        return TelemetryIngestResponse(
            status="duplicate",
            device_id=payload.device_id,
            message_id=payload.message_id,
            duplicate_count=count,
        )
    try:
        telemetry_id, order_no = _store_first(db, site, payload, events)
    except IntegrityError:
        # 并发首次上报落到唯一约束后转为重复计数，不向调用方暴露半写入状态
        db.rollback()
        count = _increment_duplicate(db, payload.device_id, payload.message_id)
        logger.warning(
            "遥测并发落库冲突,device_id=%s,message_id=%s,duplicate_count=%d",
            payload.device_id,
            payload.message_id,
            count,
        )
        return TelemetryIngestResponse(
            status="duplicate",
            device_id=payload.device_id,
            message_id=payload.message_id,
            duplicate_count=count,
        )
    logger.info(
        "遥测受理,device_id=%s,message_id=%s,telemetry_id=%d,order_no=%s",
        payload.device_id,
        payload.message_id,
        telemetry_id,
        order_no,
    )
    return TelemetryIngestResponse(
        status="accepted",
        device_id=payload.device_id,
        message_id=payload.message_id,
        duplicate_count=0,
        telemetry_id=telemetry_id,
        order_no=order_no,
    )


@router.get("/api/telemetry/dedup", response_model=DedupResponse)
def get_dedup(
    message_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    _user: object = Depends(require_roles(Role.OPS_ENGINEER, Role.PROPERTY_ADMIN)),
) -> DedupResponse:
    record = db.query(SyncDedup).filter_by(message_id=message_id).first()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="消息ID无去重记录")
    return DedupResponse(
        device_id=record.device_id,
        message_id=record.message_id,
        duplicate_count=record.duplicate_count,
        first_received_at=record.first_received_at,
    )


@router.get("/api/telemetry", response_model=list[TelemetryResponse])
def list_telemetry(
    site_code: str | None = Query(default=None, max_length=24),
    device_id: str | None = Query(default=None, max_length=32),
    level: str | None = Query(default=None),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    limit: int = Query(default=TELEMETRY_QUERY_LIMIT, ge=1, le=TELEMETRY_QUERY_MAX_LIMIT),
    db: Session = Depends(get_db),
    _user: object = Depends(require_roles(Role.OPS_ENGINEER, Role.PROPERTY_ADMIN)),
) -> list[TelemetryResponse]:
    # 时间范围由界面传入，越界时提前拒绝而不是返回空结果掩盖误操作
    if start is not None and end is not None and start > end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="起始时间不得晚于结束时间"
        )
    # 事件等级是枚举而非自由文本，避免筛选条件与落库值漂移
    if level is not None and level not in FAULT_LEVEL_VALUES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="事件等级不在契约范围内"
        )
    query = db.query(TelemetryMessage)
    if site_code is not None:
        site = db.query(Site).filter_by(code=site_code).first()
        query = query.filter(TelemetryMessage.site_id == (site.id if site is not None else -1))
    if device_id is not None:
        query = query.filter_by(device_id=device_id)
    if start is not None:
        query = query.filter(TelemetryMessage.received_at >= start)
    if end is not None:
        query = query.filter(TelemetryMessage.received_at <= end)
    messages = (
        query.order_by(TelemetryMessage.received_at.desc(), TelemetryMessage.id.desc())
        .limit(limit)
        .all()
    )
    # 事件数组存在TEXT中，等级筛选放到查询后按解析结果过滤
    if level is not None:
        messages = [
            item
            for item in messages
            if any(
                event.get("level") == level for event in _parse_events(item.protection_events_json)
            )
        ]
    return [_telemetry_response(db, item) for item in messages]


@router.get("/api/orders", response_model=list[OrderResponse])
def list_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    fault_level: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: object = Depends(require_roles(Role.OPS_ENGINEER, Role.PROPERTY_ADMIN)),
) -> list[OrderResponse]:
    # 状态筛选值同样按枚举校验，防止界面旧版本传入已废弃状态
    if status_filter is not None and status_filter not in ORDER_STATUS_VALUES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="工单状态无效"
        )
    query = db.query(MaintenanceOrder)
    if status_filter is not None:
        query = query.filter_by(status=status_filter)
    if fault_level is not None:
        query = query.filter_by(fault_level=fault_level)
    orders = query.order_by(MaintenanceOrder.created_at.desc(), MaintenanceOrder.id.desc()).all()
    return [_order_response(db, item) for item in orders]


@router.post("/api/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: CreateOrderPayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.OPS_ENGINEER)),
) -> OrderResponse:
    message = db.get(TelemetryMessage, payload.telemetry_id)
    if message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="遥测记录不存在")
    # 与自动建单路径共用冲突判定，重复建单返回409而不是静默复用
    if db.query(MaintenanceOrder).filter_by(telemetry_id=message.id).first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该遥测已生成工单")
    events = _parse_events(message.protection_events_json)
    level = _highest_level(events) if events else FaultLevel.LOW.value
    number = _create_order(db, message, level)
    db.flush()
    write_audit(
        db,
        _current_username(user),
        "order.create",
        "maintenance_order",
        number,
        {"telemetry_id": message.id, "fault_level": level},
    )
    db.commit()
    order = db.query(MaintenanceOrder).filter_by(order_no=number).first()
    logger.info("工单创建,order_no=%s,telemetry_id=%d,fault_level=%s", number, message.id, level)
    return _order_response(db, order)


@router.patch("/api/orders/{order_id}", response_model=OrderResponse)
def update_order(
    order_id: int,
    payload: UpdateOrderPayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.OPS_ENGINEER)),
) -> OrderResponse:
    order = db.get(MaintenanceOrder, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工单不存在")
    if payload.status not in ORDER_STATUS_VALUES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="工单状态无效"
        )
    # 相邻状态才允许流转，跳过处理中或回退都视为状态冲突
    if ORDER_TRANSITIONS.get(order.status) != payload.status:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="工单状态已变更或不允许越级流转"
        )
    # 关闭工单必须有可追溯的处理结论，中间状态允许先接单再补结论
    if payload.status == OrderStatus.COMPLETED.value:
        text = (payload.resolution or "").strip()
        if not RESOLUTION_MIN_LENGTH <= len(text) <= RESOLUTION_MAX_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"处理结论长度须为{RESOLUTION_MIN_LENGTH}~{RESOLUTION_MAX_LENGTH}",
            )
        order.resolution = text
    elif payload.resolution is not None:
        order.resolution = payload.resolution
    # 处理人变更只影响当前工单，不回写用户表角色
    if payload.assignee is not None:
        order.assignee = payload.assignee
    # 状态变更前后的摘要随审计一起落库，便于补正审查时还原处置顺序
    write_audit(
        db,
        _current_username(user),
        "order.status_change",
        "maintenance_order",
        order.order_no,
        {"before": order.status, "after": payload.status, "resolution": payload.resolution},
    )
    order.status = payload.status
    db.commit()
    logger.info("工单流转,order_no=%s,status=%s", order.order_no, order.status)
    return _order_response(db, order)
