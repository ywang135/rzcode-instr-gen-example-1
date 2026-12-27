"""运维审计记录查询接口。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.audit import AUDIT_ACTIONS
from backend.deps import get_db, require_roles
from backend.models import AuditLog, Role

router = APIRouter(tags=["audit"])

AUDIT_QUERY_LIMIT = 50
AUDIT_QUERY_MAX_LIMIT = 200


class AuditResponse(BaseModel):
    id: int
    actor: str
    action: str
    target_type: str
    target_id: str
    detail: dict[str, Any] | None
    created_at: datetime


def _parse_detail(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        # 历史审计串损坏时只丢失摘要，不影响记录本身的可查询性
        return None
    return parsed if isinstance(parsed, dict) else None


@router.get("/api/audit", response_model=list[AuditResponse])
def list_audit(
    action: str | None = Query(default=None),
    target_type: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=AUDIT_QUERY_LIMIT, ge=1, le=AUDIT_QUERY_MAX_LIMIT),
    db: Session = Depends(get_db),
    _user: object = Depends(require_roles(Role.OPS_ENGINEER, Role.PROPERTY_ADMIN)),
) -> list[AuditResponse]:
    # 动作按登记集合校验，避免拼接任意字符串查出无关记录
    if action is not None and action not in AUDIT_ACTIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="审计动作无效"
        )
    query = db.query(AuditLog)
    if action is not None:
        query = query.filter_by(action=action)
    if target_type is not None:
        query = query.filter_by(target_type=target_type)
    # 同毫秒内多条记录按主键倒序兜底，保证分页顺序稳定
    records = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).all()
    return [
        AuditResponse(
            id=item.id,
            actor=item.actor,
            action=item.action,
            target_type=item.target_type,
            target_id=item.target_id,
            detail=_parse_detail(item.detail_json),
            created_at=item.created_at,
        )
        for item in records
    ]
