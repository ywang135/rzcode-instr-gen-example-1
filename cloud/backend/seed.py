"""初始化三角色种子账号。"""

from __future__ import annotations

import logging
import sys

from backend.config import SEED_PASSWORD_KEYS, load_settings
from backend.database import make_engine, make_session_factory
from backend.models import Role, User, utc_now
from backend.security import hash_password

logger = logging.getLogger(__name__)

SEED_USERS = (
    ("admin", Role.PROPERTY_ADMIN.value, None, "SEED_ADMIN_PASSWORD"),
    ("owner", Role.OWNER.value, "OWNER-A001", "SEED_OWNER_PASSWORD"),
    ("ops", Role.OPS_ENGINEER.value, None, "SEED_OPS_PASSWORD"),
)


def seed_users() -> int:
    settings = load_settings()
    passwords = {
        "SEED_ADMIN_PASSWORD": settings.seed_admin_password,
        "SEED_OWNER_PASSWORD": settings.seed_owner_password,
        "SEED_OPS_PASSWORD": settings.seed_ops_password,
    }
    missing = [key for key in SEED_PASSWORD_KEYS if not passwords[key]]
    if missing:
        raise ValueError("缺少种子口令环境变量：" + ", ".join(missing))
    factory = make_session_factory(make_engine(settings.database_url))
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


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        seed_users()
    except ValueError as exc:
        logger.error("%s", exc)
        sys.exit(1)
