"""云端公平队列重排与决策理由留痕。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from backend.config import FEATURE_AUTO_DISPATCH
from backend.models import ChargeRequest, DispatchDecision, Site

QUEUE_TIMEOUT_MINUTES = 30
URGENT_RANK = 0
NORMAL_RANK = 1
TIMEOUT_RANK = 2
ZERO_KW = Decimal("0.00")
ZERO_SCORE = Decimal("0.0000")
QUEUE_SCORE_WEIGHT = 100
URGENT_SCORE_BONUS = 500


def _as_utc(value: datetime | None, fallback: datetime) -> datetime:
    if value is None:
        return fallback
    # SQLite读回的CURRENT_TIMESTAMP为naive时间，按UTC解释后再做超时比较
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _rank(request: ChargeRequest, now: datetime) -> int:
    # 超时请求沉到队尾，未超时的已审批紧急请求优先于普通请求
    created = _as_utc(request.created_at, now)
    if now - created > timedelta(minutes=QUEUE_TIMEOUT_MINUTES):
        return TIMEOUT_RANK
    return URGENT_RANK if request.urgent_approved else NORMAL_RANK


def rebuild_queue(db: Session, site_id: int, now: datetime | None = None) -> list[ChargeRequest]:
    """按紧急审批优先、先到先充、超时移队尾的规则重排并返回活动队列。"""
    now = now or datetime.now(UTC)
    active = (
        db.query(ChargeRequest)
        .filter(
            ChargeRequest.site_id == site_id,
            ChargeRequest.status.in_(("queued", "approved")),
        )
        .all()
    )
    # 排序键依次为优先级分组、创建时间与主键，保证断网恢复后顺序可复现
    active.sort(key=lambda r: (_rank(r, now), _as_utc(r.created_at, now), r.id))
    for position, request in enumerate(active, start=1):
        request.queue_position = position
    return active


def record_decision(
    db: Session,
    site: Site,
    request: ChargeRequest,
    stage: str,
    detail: str,
) -> DispatchDecision:
    """写入可解释的配额决策快照，历史决策只追加不覆盖。"""
    # 得分仅用于解释分派依据，实际配额下发仍由功能开关控制
    queue_points = max(0, (QUEUE_TIMEOUT_MINUTES - request.queue_position) * QUEUE_SCORE_WEIGHT)
    urgent_points = URGENT_SCORE_BONUS if request.urgent_approved else 0
    reason = {
        "stage": stage,
        "filter_order": ["资格过滤", "容量过滤", "紧急审批优先", "先到先充", "超时重排"],
        "snapshot_version": site.snapshot_version,
        "queue_position": request.queue_position,
        "urgent": request.urgent,
        "urgent_approved": request.urgent_approved,
        "auto_dispatch": FEATURE_AUTO_DISPATCH,
        "quota_kw": str(ZERO_KW),
        "factors": {
            "queue_points": queue_points,
            "urgent_points": urgent_points,
        },
        "detail": detail,
    }
    # 决策快照与容量配置的snapshot_version绑定，历史记录只追加不覆盖
    decision = DispatchDecision(
        site_id=site.id,
        snapshot_version=site.snapshot_version,
        request_id=request.id,
        quota_kw=ZERO_KW,
        score=Decimal(queue_points + urgent_points).quantize(Decimal("0.0001")),
        reason_json=json.dumps(reason, ensure_ascii=False),
    )
    db.add(decision)
    return decision
