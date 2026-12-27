"""运维审计记录写入辅助。"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.models import AuditLog, utc_now

logger = logging.getLogger(__name__)

AUDIT_DETAIL_MAX_LENGTH = 1000
AUDIT_ACTIONS = (
    "capacity.update",
    "request.urgent_approve",
    "request.cancel",
    "order.create",
    "order.status_change",
)


def write_audit(
    db: Session,
    actor: str,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict[str, Any] | None = None,
) -> None:
    """在调用方事务内追加一条审计，detail只保留变更前后摘要。"""
    # 动作集合固定，避免拼写差异让审计查询条件失效
    if action not in AUDIT_ACTIONS:
        logger.error("审计动作未登记,action=%s", action)
        raise ValueError(f"未登记的审计动作：{action}")
    text = None
    if detail is not None:
        # 摘要截断后再落库，避免把完整请求体或日志原样写入审计表
        text = json.dumps(detail, ensure_ascii=False, separators=(",", ":"))[
            :AUDIT_DETAIL_MAX_LENGTH
        ]
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id[:36],
            detail_json=text,
            created_at=utc_now(),
        )
    )
