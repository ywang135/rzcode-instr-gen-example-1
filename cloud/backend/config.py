"""集中加载并校验云端运行配置。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

CLOUD_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = f"sqlite:///{CLOUD_ROOT / 'dev.db'}"
# 默认仅监听本地回环地址，未显式配置时不会暴露到局域网
DEFAULT_APP_HOST = "127.0.0.1"
DEFAULT_APP_PORT = 8000
DEFAULT_MQTT_HOST = "127.0.0.1"
DEFAULT_MQTT_PORT = 1883
DEFAULT_LOG_LEVEL = "INFO"
MIN_APP_PORT = 1
MAX_APP_PORT = 65535
MIN_SECRET_LENGTH = 16
SESSION_TTL_SECONDS = 8 * 3600
SESSION_COOKIE_NAME = "hedian_session"
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 64
MAX_BCRYPT_BYTES = 72
# 交付态默认开启，保留环境变量用于现场回滚；开关在进程启动时读取一次
DEFAULT_FEATURE_AUTO_DISPATCH = True
DEFAULT_FEATURE_CLOUD_SYNC = True


def _parse_flag(raw: str, default: bool) -> bool:
    value = raw.strip().lower()
    if value in ("", "1", "true", "yes", "on"):
        return default if value == "" else True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"配置错误：功能开关须为 true/false，收到 {raw}")


FEATURE_AUTO_DISPATCH = _parse_flag(
    os.environ.get("FEATURE_AUTO_DISPATCH", ""), DEFAULT_FEATURE_AUTO_DISPATCH
)
FEATURE_CLOUD_SYNC = _parse_flag(
    os.environ.get("FEATURE_CLOUD_SYNC", ""), DEFAULT_FEATURE_CLOUD_SYNC
)

SEED_PASSWORD_KEYS = (
    "SEED_ADMIN_PASSWORD",
    "SEED_OWNER_PASSWORD",
    "SEED_OPS_PASSWORD",
)


@dataclass(frozen=True)
class Settings:
    database_url: str
    app_host: str
    app_port: int
    log_level: str
    session_secret: str
    mqtt_host: str
    mqtt_port: int
    mqtt_user: str
    mqtt_password: str
    seed_admin_password: str = ""
    seed_owner_password: str = ""
    seed_ops_password: str = ""


def _parse_port(raw: str, key: str) -> int:
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError(f"配置错误：{key} 必须是整数") from exc
    if not MIN_APP_PORT <= port <= MAX_APP_PORT:
        raise ValueError(f"配置错误：{key} 超出 {MIN_APP_PORT}~{MAX_APP_PORT}")
    return port


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """读取环境变量并检查必填项与数值范围，失败时直接指出键名。"""
    source = os.environ if env is None else env
    # 会话 Cookie 为无状态 HMAC 签名，缺少密钥时拒绝启动，避免退化成可伪造的令牌
    secret = source.get("SESSION_SECRET", "").strip()
    if len(secret) < MIN_SECRET_LENGTH:
        raise ValueError(f"缺少必填配置或长度不足：SESSION_SECRET（至少 {MIN_SECRET_LENGTH} 字符）")
    port = _parse_port(source.get("APP_PORT", str(DEFAULT_APP_PORT)), "APP_PORT")
    mqtt_port = _parse_port(source.get("MQTT_PORT", str(DEFAULT_MQTT_PORT)), "MQTT_PORT")
    return Settings(
        database_url=source.get("DATABASE_URL", DEFAULT_DATABASE_URL),
        app_host=source.get("APP_HOST", DEFAULT_APP_HOST),
        app_port=port,
        log_level=source.get("LOG_LEVEL", DEFAULT_LOG_LEVEL).upper(),
        session_secret=secret,
        mqtt_host=source.get("MQTT_HOST", DEFAULT_MQTT_HOST),
        mqtt_port=mqtt_port,
        mqtt_user=source.get("MQTT_USER", ""),
        mqtt_password=source.get("MQTT_PASSWORD", ""),
        seed_admin_password=source.get("SEED_ADMIN_PASSWORD", ""),
        seed_owner_password=source.get("SEED_OWNER_PASSWORD", ""),
        seed_ops_password=source.get("SEED_OPS_PASSWORD", ""),
    )
