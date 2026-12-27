"""AC-06 云端请求受理与分派决策留痕测试。"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from backend.config import CLOUD_ROOT, Settings
from backend.database import make_engine, make_session_factory
from backend.main import create_app
from backend.models import Charger, ChargeRequest, DispatchDecision, Site, User, utc_now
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
    url = f"sqlite:///{tmp_path / 'requests.db'}"
    alembic_cfg = Config(str(CLOUD_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = url
    command.upgrade(alembic_cfg, "head")
    factory = make_session_factory(make_engine(url))
    with factory() as db:
        for username, role, owner_ref in (
            ("admin", "property_admin", None),
            ("owner", "owner", "OWNER-A001"),
            ("other", "owner", "OWNER-B002"),
            ("ops", "ops_engineer", None),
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
        for code in ("A-01", "A-02", "A-03", "A-04"):
            db.add(Charger(site_id=site.id, code=code, rated_kw=Decimal("7.00")))
        db.commit()
    return url


@pytest.fixture()
def client(database_url: str) -> TestClient:
    return TestClient(create_app(make_settings(database_url)))


def login(client: TestClient, username: str) -> None:
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert res.status_code == 200


def submit(client: TestClient, key: str, target_kwh: str = "20.000", urgent: bool = False):
    return client.post(
        "/api/requests",
        headers={"Idempotency-Key": key},
        json={"site_code": "SITE-A", "target_kwh": target_kwh, "urgent": urgent},
    )


def test_m03_creates_request_and_decision_tables(database_url: str) -> None:
    inspector = inspect(make_engine(database_url))
    assert {"charge_requests", "dispatch_decisions"} <= set(inspector.get_table_names())
    req_indexes = {i["name"] for i in inspector.get_indexes("charge_requests")}
    dec_indexes = {i["name"] for i in inspector.get_indexes("dispatch_decisions")}
    assert {"ix_requests_site_status_pos", "uq_requests_site_idem"} <= req_indexes
    assert "ix_decisions_site_time" in dec_indexes


def test_idempotent_submit_and_decision_reason(client: TestClient, database_url: str) -> None:
    # 同一幂等键重复提交必须复用原请求，决策快照也不得重复写入
    login(client, "owner")
    first = submit(client, "idem-001")
    assert first.status_code == 201
    data = first.json()
    assert data["queue_position"] == 1
    assert data["owner_ref"] == "OWNER-A001"
    assert json.loads(data["reason_json"])["snapshot_version"] == 1
    duplicate = submit(client, "idem-001")
    assert duplicate.status_code == 200
    assert duplicate.json()["request_no"] == data["request_no"]
    factory = make_session_factory(make_engine(database_url))
    with factory() as db:
        assert db.query(ChargeRequest).count() == 1
        assert db.query(DispatchDecision).count() == 1


def test_unapproved_urgent_does_not_jump_and_approval_reorders(client: TestClient) -> None:
    # 紧急标记未审批前不得插队，物业审批后才重排并追加新的决策理由
    login(client, "owner")
    r1 = submit(client, "idem-r1", "20.000", False)
    r2 = submit(client, "idem-r2", "20.000", True)
    assert r1.status_code == 201 and r2.status_code == 201
    assert r2.json()["urgent_approved"] is False
    assert (
        client.get("/api/sites/SITE-A/requests").json()[0]["request_no"] == r1.json()["request_no"]
    )
    client.post("/api/auth/logout")
    login(client, "admin")
    approved = client.post(
        f"/api/requests/{r2.json()['id']}/urgent-approve", json={"approved": True}
    )
    assert approved.status_code == 200
    assert approved.json()["urgent_approved"] is True
    assert approved.json()["queue_position"] == 1
    assert (
        client.get("/api/sites/SITE-A/requests").json()[0]["request_no"] == r2.json()["request_no"]
    )
    reason = json.loads(approved.json()["reason_json"])
    assert reason["stage"] == "urgent_approve"
    assert reason["snapshot_version"] == 1


def test_owner_isolation_and_approval_forbidden(client: TestClient) -> None:
    # 业主不能审批紧急标记，也不能读取或取消其他业主的请求
    login(client, "owner")
    created = submit(client, "idem-iso").json()
    forbidden = client.post(
        f"/api/requests/{created['id']}/urgent-approve", json={"approved": True}
    )
    assert forbidden.status_code == 403
    client.post("/api/auth/logout")
    login(client, "other")
    assert client.get(f"/api/requests/{created['id']}").status_code == 403
    client.post("/api/auth/logout")
    login(client, "admin")
    assert client.get(f"/api/requests/{created['request_no']}").status_code == 200
    assert client.post(f"/api/requests/{created['id']}/cancel").status_code == 200


def test_ui03_page_is_served(client: TestClient) -> None:
    # 页面由静态目录托管，空队列提示须包含在初始渲染模板中
    res = client.get("/requests.html")
    assert res.status_code == 200
    assert "当前无排队请求" in res.text
