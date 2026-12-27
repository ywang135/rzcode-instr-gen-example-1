"""AC-11 运维监控台与审计记录测试。"""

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
from backend.models import AuditLog, Charger, Site, User, utc_now
from backend.security import hash_password

TEST_SECRET = "unit-test-session-secret-key"
TEST_PASSWORD = "TestPass-2026"
TELEMETRY_PAYLOAD = {
    "device_id": "A-01",
    "message_id": "msg-001",
    "firmware_version": "0.1.0",
    "sequence": 1,
    "total_power_kw": "6.50",
    "protection_events": [{"level": "high", "type": "ground_fault"}],
}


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
    url = f"sqlite:///{tmp_path / 'ops.db'}"
    alembic_cfg = Config(str(CLOUD_ROOT / "alembic.ini"))
    alembic_cfg.attributes["database_url"] = url
    command.upgrade(alembic_cfg, "head")
    factory = make_session_factory(make_engine(url))
    with factory() as db:
        for username, role in (
            ("admin", "property_admin"),
            ("owner", "owner"),
            ("ops", "ops_engineer"),
        ):
            db.add(
                User(
                    username=username,
                    password_hash=hash_password(TEST_PASSWORD),
                    role=role,
                    created_at=utc_now(),
                    updated_at=utc_now(),
                )
            )
        site = Site(code="SITE-A", transformer_limit_kw=Decimal("120.00"), snapshot_version=1)
        db.add(site)
        db.flush()
        for code in ("A-01", "A-02"):
            db.add(Charger(site_id=site.id, code=code, rated_kw=Decimal("7.00")))
        db.commit()
    return url


@pytest.fixture()
def client(database_url: str) -> TestClient:
    return TestClient(create_app(make_settings(database_url)))


def login(client: TestClient, username: str) -> None:
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert res.status_code == 200


def test_m05_creates_audit_table_and_index(database_url: str) -> None:
    inspector = inspect(make_engine(database_url))
    assert "audit_logs" in set(inspector.get_table_names())
    indexes = {i["name"] for i in inspector.get_indexes("audit_logs")}
    assert "ix_audit_created_at" in indexes


def test_ac11_monitor_order_flow_and_audit(client: TestClient, database_url: str) -> None:
    # 容量变更、紧急审批与工单流转依次产生可查询的审计链
    login(client, "admin")
    snapshot = client.get("/api/sites/SITE-A/capacity")
    assert snapshot.status_code == 200
    changed = client.put(
        "/api/sites/SITE-A/capacity",
        json={
            "transformer_limit_kw": "130.00",
            "snapshot_version": snapshot.json()["snapshot_version"],
        },
    )
    assert changed.status_code == 200
    created_request = client.post(
        "/api/requests",
        headers={"Idempotency-Key": "ops-idem-001"},
        json={"site_code": "SITE-A", "target_kwh": "20.000", "urgent": True},
    )
    assert created_request.status_code == 201
    request_no = created_request.json()["request_no"]
    approved = client.post(f"/api/requests/{request_no}/urgent-approve", json={"approved": True})
    assert approved.status_code == 200

    ingest = client.post("/api/telemetry", json=TELEMETRY_PAYLOAD)
    assert ingest.status_code == 200
    client.post("/api/auth/logout")
    login(client, "ops")
    telemetry = client.get(
        "/api/telemetry",
        params={
            "site_code": "SITE-A",
            "start": "2026-01-01T00:00:00",
            "end": "2027-01-01T00:00:00",
        },
    )
    assert telemetry.status_code == 200
    assert telemetry.json()[0]["firmware_version"] == "0.1.0"
    assert telemetry.json()[0]["message_id"] == "msg-001"
    dedup = client.get("/api/telemetry/dedup", params={"message_id": "msg-001"})
    assert dedup.status_code == 200

    orders = client.get("/api/orders")
    assert orders.status_code == 200
    order = orders.json()[0]
    assert order["firmware_version"] == "0.1.0"
    order_id = order["id"]
    # 越级流转被拒绝且状态不变，失败操作不应写入审计
    # 越级流转必须同时满足409、状态不变、无新增审计
    illegal = client.patch(
        f"/api/orders/{order_id}", json={"status": "completed", "resolution": "现场复查完毕"}
    )
    assert illegal.status_code == 409
    assert client.get("/api/orders").json()[0]["status"] == "pending"
    assert client.patch(f"/api/orders/{order_id}", json={"status": "processing"}).status_code == 200
    closed = client.patch(
        f"/api/orders/{order_id}",
        json={"status": "completed", "resolution": "更换接地线缆后复测通过"},
    )
    assert closed.status_code == 200
    assert closed.json()["resolution"] == "更换接地线缆后复测通过"

    audit = client.get("/api/audit")
    assert audit.status_code == 200
    records = audit.json()
    actions = {item["action"] for item in records}
    assert {"capacity.update", "request.urgent_approve", "order.status_change"} <= actions
    for item in records:
        assert item["actor"] in ("admin", "ops")
        assert item["target_type"] and item["target_id"] and item["created_at"]
    capacity_record = next(item for item in records if item["action"] == "capacity.update")
    assert capacity_record["detail"]["after"]["transformer_limit_kw"].startswith("130")
    status_records = [item for item in records if item["action"] == "order.status_change"]
    assert len(status_records) == 2
    assert {item["detail"]["after"] for item in status_records} == {"processing", "completed"}
    assert (
        client.get("/api/audit", params={"action": "capacity.update"}).json()[0]["actor"] == "admin"
    )
    assert client.get("/api/audit", params={"action": "unknown.action"}).status_code == 422

    for page, marker in (
        ("/telemetry.html", "该消息ID已接收，未重复写入"),
        ("/orders.html", "审计记录"),
    ):
        res = client.get(page)
        assert res.status_code == 200
        assert marker in res.text

    factory = make_session_factory(make_engine(database_url))
    with factory() as db:
        assert db.query(AuditLog).count() == len(records)
        assert all(
            json.loads(item.detail_json) is not None
            for item in db.query(AuditLog).all()
            if item.detail_json
        )


def test_audit_permissions_and_action_filter(client: TestClient) -> None:
    assert client.get("/api/audit").status_code == 401
    login(client, "owner")
    assert client.get("/api/audit").status_code == 403
    assert client.patch("/api/orders/1", json={"status": "processing"}).status_code == 403
