"""AC-03 桩群与容量配置约束测试。"""

from __future__ import annotations

from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from backend.config import CLOUD_ROOT, Settings
from backend.database import make_engine, make_session_factory
from backend.main import create_app
from backend.models import Charger, Site, User, utc_now
from backend.security import hash_password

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


@pytest.fixture()
def database_url(tmp_path) -> str:
    # 每个用例使用独立临时库并执行完整迁移链，避免状态互相污染
    url = f"sqlite:///{tmp_path / 'capacity.db'}"
    alembic_cfg = Config(str(CLOUD_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = url
    command.upgrade(alembic_cfg, "head")
    factory = make_session_factory(make_engine(url))
    with factory() as db:
        for username, role, owner_ref in (
            ("admin", "property_admin", None),
            ("owner", "owner", "OWNER-A001"),
        ):
            db.add(
                User(
                    username=username,
                    password_hash=hash_password(TEST_PASSWORD),
                    role=role,
                    owner_ref=owner_ref,
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
            )
        site = Site(code="SITE-A", transformer_limit_kw=Decimal("120.00"), snapshot_version=1)
        db.add(site)
        db.flush()
        for code, rated in (("A-01", Decimal("7.00")), ("A-02", Decimal("11.00"))):
            db.add(Charger(site_id=site.id, code=code, rated_kw=rated))
        db.commit()
    return url


@pytest.fixture()
def client(database_url: str) -> TestClient:
    return TestClient(create_app(make_settings(database_url)))


def login(client: TestClient, username: str) -> None:
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert res.status_code == 200


def test_m02_creates_sites_and_chargers_with_constraints(database_url: str) -> None:
    inspector = inspect(make_engine(database_url))
    assert {"sites", "chargers"} <= set(inspector.get_table_names())
    site_indexes = {i["name"] for i in inspector.get_indexes("sites")}
    charger_indexes = {i["name"] for i in inspector.get_indexes("chargers")}
    assert "uq_sites_code" in site_indexes
    assert {"ix_chargers_site_id", "uq_chargers_site_code"} <= charger_indexes
    engine = make_engine(database_url)
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(
            text(
                "INSERT INTO sites (code, transformer_limit_kw, snapshot_version) VALUES ('SITE-B', 10, 1)"
            )
        )


def test_get_capacity_shows_overview_and_chargers(client: TestClient) -> None:
    login(client, "admin")
    res = client.get("/api/sites/SITE-A/capacity")
    assert res.status_code == 200
    data = res.json()
    assert data["transformer_limit_kw"] == "120.00"
    assert data["active_power_kw"] == "0.00"
    assert data["remaining_kw"] == "120.00"
    assert data["snapshot_version"] == 1
    assert [c["code"] for c in data["chargers"]] == ["A-01", "A-02"]


def test_valid_capacity_update_increments_version(client: TestClient) -> None:
    login(client, "admin")
    res = client.put(
        "/api/sites/SITE-A/capacity",
        json={"transformer_limit_kw": "150.00", "snapshot_version": 1},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["transformer_limit_kw"] == "150.00"
    assert data["remaining_kw"] == "150.00"
    assert data["snapshot_version"] == 2


def test_invalid_capacity_and_rated_kw_keep_old_snapshot(client: TestClient) -> None:
    # 校验失败必须保留旧快照，否则界面概况卡与数据库实际生效值会出现分歧
    login(client, "admin")
    bad_limit = client.put(
        "/api/sites/SITE-A/capacity",
        json={"transformer_limit_kw": "10.00", "snapshot_version": 1},
    )
    assert bad_limit.status_code == 422
    bad_rated = client.put(
        "/api/sites/SITE-A/capacity",
        json={
            "transformer_limit_kw": "120.00",
            "snapshot_version": 1,
            "chargers": [{"code": "A-01", "rated_kw": "200.00"}],
        },
    )
    assert bad_rated.status_code == 422
    current = client.get("/api/sites/SITE-A/capacity").json()
    assert current["transformer_limit_kw"] == "120.00"
    assert current["snapshot_version"] == 1


def test_stale_version_returns_conflict_and_owner_is_forbidden(client: TestClient) -> None:
    # 乐观并发冲突与角色越权分别返回409与403，错误提示须可区分
    login(client, "admin")
    assert (
        client.put(
            "/api/sites/SITE-A/capacity",
            json={"transformer_limit_kw": "130.00", "snapshot_version": 1},
        ).status_code
        == 200
    )
    stale = client.put(
        "/api/sites/SITE-A/capacity",
        json={"transformer_limit_kw": "140.00", "snapshot_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"] == "快照版本已变更，请刷新后重试"
    client.post("/api/auth/logout")
    login(client, "owner")
    forbidden = client.put(
        "/api/sites/SITE-A/capacity",
        json={"transformer_limit_kw": "140.00", "snapshot_version": 2},
    )
    assert forbidden.status_code == 403


def test_ui02_page_is_served(client: TestClient) -> None:
    res = client.get("/capacity.html")
    assert res.status_code == 200
    assert "剩余可分配功率" in res.text
