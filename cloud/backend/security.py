"""密码哈希与签名会话令牌。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from dataclasses import dataclass

import bcrypt

from backend.config import (
    MAX_BCRYPT_BYTES,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    SESSION_TTL_SECONDS,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionClaims:
    username: str
    role: str
    expires_at: int


def check_password_policy(password: str) -> None:
    # bcrypt 只取前72字节，超出部分被静默忽略会导致不同口令等价，因此显式拒绝
    encoded = password.encode("utf-8")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(f"密码长度须为 {MIN_PASSWORD_LENGTH}~{MAX_PASSWORD_LENGTH} 字符")
    if len(encoded) > MAX_BCRYPT_BYTES:
        raise ValueError("密码编码后不得超过72字节")


def hash_password(password: str) -> str:
    check_password_policy(password)
    # 哈希结果自带算法标记与随机盐，数据库只保留这一列即可完成校验
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        logger.warning("密码哈希格式非法，拒绝登录")
        return False


def create_session_token(
    username: str, role: str, secret: str, ttl: int = SESSION_TTL_SECONDS
) -> str:
    expires_at = int(time.time()) + ttl
    raw = f"{username}|{role}|{expires_at}".encode()
    payload = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    signature = hmac.new(
        secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256
    ).hexdigest()
    return f"{payload}.{signature}"


def parse_session_token(token: str, secret: str) -> SessionClaims | None:
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload, signature = parts
    # 固定时间比较避免通过响应耗时推断签名前缀
    expected = hmac.new(secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    padded = payload + "=" * (-len(payload) % 4)
    try:
        fields = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").split("|")
        if len(fields) != 3:
            return None
        username, role, expires_raw = fields
        expires_at = int(expires_raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if expires_at <= int(time.time()):
        return None
    return SessionClaims(username=username, role=role, expires_at=expires_at)
