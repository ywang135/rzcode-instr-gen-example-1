"""初始化三角色种子账号与站点桩群档案。"""

from __future__ import annotations

import logging
import sys
from decimal import Decimal

from backend.config import SEED_PASSWORD_KEYS, Settings, load_settings
from backend.database import make_engine, make_session_factory
from backend.models import Charger, Role, Site, User, utc_now
from backend.security import hash_password

logger = logging.getLogger(__name__)

SEED_USERS = (
    ("admin", Role.PROPERTY_ADMIN.value, None, "SEED_ADMIN_PASSWORD"),
    ("owner", Role.OWNER.value, "OWNER-A001", "SEED_OWNER_PASSWORD"),
    ("ops", Role.OPS_ENGINEER.value, None, "SEED_OPS_PASSWORD"),
)
SEED_SITE_CODE = "SITE-A"
SEED_SITE_LIMIT_KW = Decimal("120.00")
SEED_CHARGER_RATED_KW = (
    ("A-01", Decimal("7.00")),
    ("A-02", Decimal("11.00")),
    ("A-03", Decimal("7.00")),
    ("A-04", Decimal("11.00")),
)


def seed_users(settings: Settings | None = None) -> int:
    cfg = settings or load_settings()
    passwords = {
        "SEED_ADMIN_PASSWORD": cfg.seed_admin_password,
        "SEED_OWNER_PASSWORD": cfg.seed_owner_password,
        "SEED_OPS_PASSWORD": cfg.seed_ops_password,
    }
    missing = [key for key in SEED_PASSWORD_KEYS if not passwords[key]]
    if missing:
        raise ValueError("缺少种子口令环境变量：" + ", ".join(missing))
    factory = make_session_factory(make_engine(cfg.database_url))
    created = 0
    with factory() as db:
        for username, role, owner_ref, key in SEED_USERS:
            # 已存在账号跳过，重复执行种子脚本不会覆盖部署方修改的口令
            if db.query(User).filter_by(username=username).first() is not None:
                continue
            db.add(
                User(
                    username=username,
                    password_hash=hash_password(passwords[key]),
                    role=role,
                    owner_ref=owner_ref,
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
            )
            created += 1
        db.commit()
    logger.info("种子账号初始化完成,created=%d", created)
    return created


def seed_topology(settings: Settings | None = None) -> int:
    cfg = settings or load_settings()
    factory = make_session_factory(make_engine(cfg.database_url))
    # 按自然键跳过已存在的站点与桩，重复执行不会清空部署方维护的配置
    created = 0
    with factory() as db:
        site = db.query(Site).filter_by(code=SEED_SITE_CODE).first()
        if site is None:
            site = Site(
                code=SEED_SITE_CODE,
                transformer_limit_kw=SEED_SITE_LIMIT_KW,
                snapshot_version=1,
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            db.add(site)
            db.flush()
            created += 1
        for code, rated_kw in SEED_CHARGER_RATED_KW:
            if db.query(Charger).filter_by(site_id=site.id, code=code).first() is not None:
                continue
            db.add(
                Charger(
                    site_id=site.id,
                    code=code,
                    rated_kw=rated_kw,
                    stage_constraint="cc_cv",
                    status="idle",
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
            )
            created += 1
        db.commit()
    logger.info("种子站点桩群初始化完成,created=%d", created)
    return created


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        seed_users()
        seed_topology()
    except ValueError as exc:
        logger.error("%s", exc)
        sys.exit(1)
