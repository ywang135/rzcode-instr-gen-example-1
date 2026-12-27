"""站点桩群档案与容量快照接口。"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.audit import write_audit
from backend.constants import (
    CHARGER_RATED_MAX_KW,
    CHARGER_RATED_MIN_KW,
    KW_QUANT,
    TRANSFORMER_LIMIT_MAX_KW,
    TRANSFORMER_LIMIT_MIN_KW,
    ChargerStatus,
    StageConstraint,
)
from backend.deps import get_db, require_roles
from backend.models import Charger, Role, Site, User, utc_now

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sites", tags=["capacity"])

MAX_CHARGERS_PER_UPDATE = 64
ZERO_KW = Decimal("0.00")


class ChargerItem(BaseModel):
    # 桩编号正则与站点编号同源，避免配置页与现场扫码采用不同拼写规则
    code: str = Field(min_length=3, max_length=24, pattern=r"^[A-Z0-9-]{3,24}$")
    rated_kw: Decimal
    stage_constraint: StageConstraint = StageConstraint.CC_CV
    status: ChargerStatus = ChargerStatus.IDLE


class CapacityUpdateRequest(BaseModel):
    transformer_limit_kw: Decimal
    snapshot_version: int = Field(ge=1)
    chargers: list[ChargerItem] = Field(default_factory=list, max_length=MAX_CHARGERS_PER_UPDATE)


class CapacitySnapshotResponse(BaseModel):
    site_code: str
    transformer_limit_kw: Decimal
    active_power_kw: Decimal
    remaining_kw: Decimal
    snapshot_version: int
    chargers: list[ChargerItem]


def _quantize_kw(value: Decimal, field_name: str) -> Decimal:
    try:
        return value.quantize(KW_QUANT)
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{field_name} 须为数值"
        ) from exc


def _validate_capacity(payload: CapacityUpdateRequest) -> Decimal:
    # 单桩额定功率不得大于站点上限，否则即使只有一台桩充电也会超过变压器容量
    limit = _quantize_kw(payload.transformer_limit_kw, "transformer_limit_kw")
    if not TRANSFORMER_LIMIT_MIN_KW <= limit <= TRANSFORMER_LIMIT_MAX_KW:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="站点容量上限须在 30.00~2000.00 kW 之间",
        )
    seen: set[str] = set()
    for item in payload.chargers:
        rated = _quantize_kw(item.rated_kw, "rated_kw")
        if not CHARGER_RATED_MIN_KW <= rated <= CHARGER_RATED_MAX_KW or rated > limit:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"桩 {item.code} 额定功率超出允许范围或大于站点容量上限",
            )
        if item.code in seen:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"桩编号重复：{item.code}",
            )
        seen.add(item.code)
    return limit


def _apply_chargers(db: Session, site: Site, items: list[ChargerItem]) -> None:
    # 仅按桩编号新增或更新，不物理删除桩，以免已有充电请求与遥测记录失去外键目标
    existing = {c.code: c for c in db.query(Charger).filter_by(site_id=site.id).all()}
    for item in items:
        rated = _quantize_kw(item.rated_kw, "rated_kw")
        charger = existing.get(item.code)
        if charger is None:
            db.add(
                Charger(
                    site_id=site.id,
                    code=item.code,
                    rated_kw=rated,
                    stage_constraint=item.stage_constraint.value,
                    status=item.status.value,
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
            )
            continue
        charger.rated_kw = rated
        charger.stage_constraint = item.stage_constraint.value
        charger.status = item.status.value
        charger.updated_at = utc_now()


def _build_snapshot(db: Session, site: Site) -> CapacitySnapshotResponse:
    # 按桩编号排序，保证队列看板与配置页的行顺序在刷新前后一致
    chargers = db.query(Charger).filter_by(site_id=site.id).order_by(Charger.code).all()
    limit = _quantize_kw(site.transformer_limit_kw, "transformer_limit_kw")
    # 尚无在充配额记录，在充总功率按0计，剩余可分配功率即当前容量上限
    return CapacitySnapshotResponse(
        site_code=site.code,
        transformer_limit_kw=limit,
        active_power_kw=ZERO_KW,
        remaining_kw=limit - ZERO_KW,
        snapshot_version=site.snapshot_version,
        chargers=[
            ChargerItem(
                code=c.code,
                rated_kw=_quantize_kw(c.rated_kw, "rated_kw"),
                stage_constraint=StageConstraint(c.stage_constraint),
                status=ChargerStatus(c.status),
            )
            for c in chargers
        ],
    )


# 查看快照允许运维工程师只读核对，修改快照仅社区物业管理员可执行
@router.get("/{site_code}/capacity", response_model=CapacitySnapshotResponse)
def get_capacity(
    site_code: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles(Role.PROPERTY_ADMIN, Role.OPS_ENGINEER)),
) -> CapacitySnapshotResponse:
    site = db.query(Site).filter_by(code=site_code).first()
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="站点不存在")
    return _build_snapshot(db, site)


@router.put("/{site_code}/capacity", response_model=CapacitySnapshotResponse)
def update_capacity(
    site_code: str,
    payload: CapacityUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(Role.PROPERTY_ADMIN)),
) -> CapacitySnapshotResponse:
    # 先完成参数与范围校验，再执行版本条件更新，避免非法请求推进快照版本
    limit = _validate_capacity(payload)
    site = db.query(Site).filter_by(code=site_code).first()
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="站点不存在")
    # 条件更新保证并发下旧版本快照无法覆盖新版本
    stmt = (
        update(Site)
        .where(Site.id == site.id, Site.snapshot_version == payload.snapshot_version)
        .values(
            transformer_limit_kw=limit,
            snapshot_version=site.snapshot_version + 1,
            updated_at=utc_now(),
        )
    )
    result = db.execute(stmt)
    # 条件更新未命中时先回滚，避免后续桩档案写入与旧版本并发混杂
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="快照版本已变更，请刷新后重试"
        )
    if payload.chargers:
        _apply_chargers(db, site, payload.chargers)
    # 审计与容量快照在同一事务提交，失败时两者一起回滚
    write_audit(
        db,
        user.username,
        "capacity.update",
        "site",
        site.code,
        {
            "before": {
                "transformer_limit_kw": str(site.transformer_limit_kw),
                "snapshot_version": payload.snapshot_version,
            },
            "after": {"transformer_limit_kw": str(limit), "chargers": len(payload.chargers or [])},
        },
    )
    db.commit()
    db.refresh(site)
    logger.info(
        "容量快照生效,site=%s,version=%d,actor=%s", site.code, site.snapshot_version, user.username
    )
    return _build_snapshot(db, site)
