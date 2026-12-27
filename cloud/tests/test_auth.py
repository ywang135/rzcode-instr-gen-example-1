"""AC-02 云端骨架、登录与 M01 迁移测试。"""

from __future__ import annotations

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from backend.config import CLOUD_ROOT, SESSION_COOKIE_NAME, Settings
from backend.database import make_engine, make_session_factory
from backend.main import create_app
from backend.models import User, utc_now
from backend.security import create_session_token, hash_password, parse_session_token

TEST_SECRET = "unit-test-session-secret-key"
TEST_PASSWORD = "TestPass-2026"


def make_settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        app_host="127.0.0.1",
        app_port=8000,
        log_level="WARNING",
        session_secret=TEST_SECRET,
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        mqtt_user="",
        mqtt_password="",
    )


def add_user(database_url: str, username: str, role: str, owner_ref: str | None = None) -> User:
    factory = make_session_factory(make_engine(database_url))
    with factory() as db:
        user = User(
            username=username,
            password_hash=hash_password(TEST_PASSWORD),
            role=role,
            owner_ref=owner_ref,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


@pytest.fixture()
def database_url(tmp_path) -> str:
    url = f"sqlite:///{tmp_path / 'auth.db'}"
    alembic_cfg = Config(str(CLOUD_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = url
    command.upgrade(alembic_cfg, "head")
    return url


@pytest.fixture()
def client(database_url: str) -> TestClient:
    return TestClient(create_app(make_settings(database_url)))


def test_m01_creates_users_with_constraints(database_url: str) -> None:
    engine = make_engine(database_url)
    inspector = inspect(engine)
    assert "users" in inspector.get_table_names()
    constraints = {c["name"] for c in inspector.get_check_constraints("users")}
    assert "ck_users_role" in constraints
    indexes = {i["name"] for i in inspector.get_indexes("users")}
    assert {"uq_users_username", "uq_users_owner_ref"} <= indexes
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO users (username, password_hash, role) "
                "VALUES ('bad', 'hash', 'unknown_role')"
            )
        )
    add_user(database_url, "admin", "property_admin")
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text("INSERT INTO users (username, password_hash, role) VALUES ('admin', 'x', 'owner')")
        )


def test_health_returns_ok(client: TestClient) -> None:
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_login_success_and_session_lifecycle(client: TestClient, database_url: str) -> None:
    add_user(database_url, "admin", "property_admin")
    res = client.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD})
    assert res.status_code == 200
    assert res.json()["role"] == "property_admin"
    cookie = res.headers.get("set-cookie", "")
    assert SESSION_COOKIE_NAME in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_login_failure_is_generic(client: TestClient, database_url: str) -> None:
    add_user(database_url, "admin", "property_admin")
    wrong = client.post("/api/auth/login", json={"username": "admin", "password": "WrongPass-2026"})
    missing = client.post("/api/auth/login", json={"username": "ghost", "password": TEST_PASSWORD})
    assert wrong.status_code == 401 and missing.status_code == 401
    assert wrong.json()["detail"] == missing.json()["detail"] == "用户名或密码错误"
    assert "admin" not in wrong.text and "ghost" not in missing.text
    with make_session_factory(make_engine(database_url))() as db:
        stored = db.query(User).filter_by(username="admin").one()
        assert TEST_PASSWORD not in stored.password_hash
        assert stored.password_hash.startswith("$2")


def test_expired_session_token_is_rejected() -> None:
    token = create_session_token("admin", "property_admin", TEST_SECRET, ttl=-1)
    assert parse_session_token(token, TEST_SECRET) is None
