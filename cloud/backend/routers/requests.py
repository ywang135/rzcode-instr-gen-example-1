"""充电请求受理、紧急审批与分派决策留痕接口。"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.audit import write_audit
from backend.constants import KWH_QUANT
from backend.deps import get_db, require_roles
from backend.models import Charger, ChargeRequest, DispatchDecision, Role, Site, User, utc_now
from backend.queue.fair_queue import rebuild_queue, record_decision

logger = logging.getLogger(__name__)

router = APIRouter(tags=["requests"])

TARGET_KWH_MIN = Decimal("5.000")
TARGET_KWH_MAX = Decimal("100.000")
ACTIVE_STATUSES = ("queued", "approved")


class CreateRequestPayload(BaseModel):
    site_code: str = Field(default="SITE-A", min_length=3, max_length=24)
    charger_code: str | None = Field(default=None, max_length=24)
    target_kwh: Decimal
    urgent: bool = False
    owner_ref: str | None = Field(default=None, max_length=40)


class UrgentApprovePayload(BaseModel):
    approved: bool


class RequestResponse(BaseModel):
    id: int
    request_no: str
    site_code: str
    owner_ref: str
    charger_code: str
    target_kwh: Decimal
    urgent: bool
    urgent_approved: bool
    queue_position: int
    status: str
    quota_kw: Decimal | None = None
    reason_json: str | None = None
    snapshot_version: int


def _quantize_kwh(value: Decimal) -> Decimal:
    try:
        return value.quantize(KWH_QUANT)
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="目标电量须为数值"
        ) from exc


def _find_request(db: Session, identifier: str) -> ChargeRequest:
    # 同时支持数据库主键与业务请求编号，前端与接口调用方均可使用
    if identifier.isdigit():
        found = db.get(ChargeRequest, int(identifier))
    else:
        found = db.query(ChargeRequest).filter_by(request_no=identifier).first()
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="充电请求不存在")
    return found


def _build_response(db: Session, request: ChargeRequest) -> RequestResponse:
    site = db.get(Site, request.site_id)
    charger = db.get(Charger, request.charger_id)
    decision = (
        db.query(DispatchDecision)
        .filter_by(request_id=request.id)
        .order_by(DispatchDecision.id.desc())
        .first()
    )
    return RequestResponse(
        id=request.id,
        request_no=request.request_no,
        site_code=site.code,
        owner_ref=request.owner_ref,
        charger_code=charger.code,
        target_kwh=request.target_kwh,
        urgent=request.urgent,
        urgent_approved=request.urgent_approved,
        queue_position=request.queue_position,
        status=request.status,
        quota_kw=decision.quota_kw if decision else None,
        reason_json=decision.reason_json if decision else None,
        snapshot_version=site.snapshot_version,
    )


def _pick_charger(db: Session, site: Site, charger_code: str | None) -> Charger:
    # 未指定桩位时优先分配空闲桩，站点无空闲桩则返回409而非静默排队
    if charger_code is not None:
        charger = db.query(Charger).filter_by(site_id=site.id, code=charger_code).first()
        if charger is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="站点内不存在该充电桩"
            )
        return charger
    charger = (
        db.query(Charger).filter_by(site_id=site.id, status="idle").order_by(Charger.code).first()
    )
    if charger is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="站点暂无可用充电桩")
    return charger


def _resolve_owner_ref(user: User, requested: str | None) -> str:
    # 业主身份只能使用账号绑定的脱敏标识，不能通过请求体冒用他人标识
    if user.role == Role.OWNER.value:
        if not user.owner_ref:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="账号未绑定业主标识")
        return user.owner_ref
    return requested or "ADMIN-PROXY"


@router.post("/api/requests", response_model=RequestResponse, status_code=status.HTTP_201_CREATED)
def create_charge_request(
    payload: CreateRequestPayload,
    response: Response,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=64),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.OWNER, Role.PROPERTY_ADMIN)),
) -> RequestResponse:
    if not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="幂等键不能为空"
        )
    target = _quantize_kwh(payload.target_kwh)
    if not TARGET_KWH_MIN <= target <= TARGET_KWH_MAX:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="目标电量须在5~100 kWh之间"
        )
    site = db.query(Site).filter_by(code=payload.site_code).first()
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="站点不存在")
    # 幂等键按站点隔离，重复提交直接返回已受理请求，不推进队列版本
    existing = (
        db.query(ChargeRequest).filter_by(site_id=site.id, idempotency_key=idempotency_key).first()
    )
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _build_response(db, existing)
    charger = _pick_charger(db, site, payload.charger_code)
    owner_ref = _resolve_owner_ref(user, payload.owner_ref)
    request = ChargeRequest(
        request_no="REQ-" + uuid4().hex[:12].upper(),
        site_id=site.id,
        owner_ref=owner_ref,
        charger_id=charger.id,
        target_kwh=target,
        urgent=payload.urgent,
        urgent_approved=False,
        queue_position=0,
        status="queued",
        idempotency_key=idempotency_key,
        created_at=utc_now(),
    )
    db.add(request)
    db.flush()
    # 先重排队列得到稳定序号，再按当前快照版本写入决策理由
    rebuild_queue(db, site.id)
    record_decision(
        db,
        site,
        request,
        "accept",
        "紧急标记待物业审批，未审批不参与插队" if payload.urgent else "请求受理，按先到先充排队",
    )
    db.commit()
    logger.info("充电请求受理,request_no=%s,owner=%s", request.request_no, user.username)
    return _build_response(db, request)


@router.get("/api/sites/{site_code}/requests", response_model=list[RequestResponse])
def list_charge_requests(
    site_code: str,
    only_mine: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.OWNER, Role.PROPERTY_ADMIN, Role.OPS_ENGINEER)),
) -> list[RequestResponse]:
    site = db.query(Site).filter_by(code=site_code).first()
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="站点不存在")
    query = db.query(ChargeRequest).filter(ChargeRequest.site_id == site.id)
    # 业主角色只能读取自身脱敏标识对应的请求，物业与运维可查看全站排队
    if user.role == Role.OWNER.value or only_mine:
        query = query.filter(ChargeRequest.owner_ref == (user.owner_ref or ""))
    items = query.order_by(ChargeRequest.queue_position, ChargeRequest.id).all()
    return [_build_response(db, item) for item in items]


@router.get("/api/requests/{request_id}", response_model=RequestResponse)
def get_charge_request(
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.OWNER, Role.PROPERTY_ADMIN, Role.OPS_ENGINEER)),
) -> RequestResponse:
    found = _find_request(db, request_id)
    if user.role == Role.OWNER.value and found.owner_ref != user.owner_ref:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看他人充电请求")
    return _build_response(db, found)


@router.post("/api/requests/{request_id}/urgent-approve", response_model=RequestResponse)
def approve_urgent_request(
    request_id: str,
    payload: UrgentApprovePayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.PROPERTY_ADMIN)),
) -> RequestResponse:
    # 紧急标记只有物业审批通过后才参与插队，避免业主自行提权
    found = _find_request(db, request_id)
    # 已进入充电或已结束的请求不允许再改变插队优先级
    if found.status not in ACTIVE_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="请求已结束，无法审批")
    site = db.get(Site, found.site_id)
    found.urgent_approved = payload.approved
    found.status = "approved" if payload.approved else "queued"
    rebuild_queue(db, site.id)
    record_decision(
        db,
        site,
        found,
        "urgent_approve",
        "物业审批通过紧急标记，参与插队" if payload.approved else "物业驳回紧急标记，维持先到先充",
    )
    write_audit(
        db,
        user.username,
        "request.urgent_approve",
        "charge_request",
        found.request_no,
        {"approved": payload.approved, "status": found.status},
    )
    db.commit()
    logger.info(
        "紧急标记审批,request_no=%s,approved=%s,actor=%s",
        found.request_no,
        payload.approved,
        user.username,
    )
    return _build_response(db, found)


@router.post("/api/requests/{request_id}/cancel", response_model=RequestResponse)
def cancel_charge_request(
    request_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.OWNER, Role.PROPERTY_ADMIN)),
) -> RequestResponse:
    found = _find_request(db, request_id)
    if user.role == Role.OWNER.value and found.owner_ref != user.owner_ref:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权取消他人充电请求")
    if found.status not in ACTIVE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="请求已进入充电或已结束，无法取消"
        )
    site = db.get(Site, found.site_id)
    found.status = "cancelled"
    rebuild_queue(db, site.id)
    write_audit(db, user.username, "request.cancel", "charge_request", found.request_no, None)
    db.commit()
    return _build_response(db, found)
