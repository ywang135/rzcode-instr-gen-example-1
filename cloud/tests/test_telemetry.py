"""AC-09 遥测幂等去重与运维工单处理测试。"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from backend.config import CLOUD_ROOT, Settings
from backend.database import make_engine, make_session_factory
from backend.main import create_app
from backend.models import MaintenanceOrder, Site, SyncDedup, TelemetryMessage, User, utc_now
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
    url = f"sqlite:///{tmp_path / 'telemetry.db'}"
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
        db.add(Site(code="SITE-A", transformer_limit_kw=Decimal("120.00"), snapshot_version=1))
        db.commit()
    return url


@pytest.fixture()
def client(database_url: str) -> TestClient:
    return TestClient(create_app(make_settings(database_url)))


def login(client: TestClient, username: str) -> None:
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert res.status_code == 200


def ingest(client: TestClient, **overrides):
    # 同一消息体可复用于首次受理与重复上报两种场景
    payload = dict(TELEMETRY_PAYLOAD)
    payload.update(overrides)
    return client.post("/api/telemetry", json=payload)


def test_m04_creates_tables_and_unique_indexes(database_url: str) -> None:
    inspector = inspect(make_engine(database_url))
    tables = set(inspector.get_table_names())
    assert {"telemetry_messages", "sync_dedup", "maintenance_orders"} <= tables
    telemetry_indexes = {i["name"] for i in inspector.get_indexes("telemetry_messages")}
    order_indexes = {i["name"] for i in inspector.get_indexes("maintenance_orders")}
    assert {"uq_telemetry_device_message", "ix_telemetry_site_received"} <= telemetry_indexes
    assert {"uq_orders_order_no", "uq_orders_telemetry"} <= order_indexes


def test_ac09_duplicate_ingest_keeps_single_order(client: TestClient, database_url: str) -> None:
    # 首次受理应同时产生遥测与高等级工单
    first = ingest(client)
    assert first.status_code == 200
    accepted = first.json()
    assert accepted["status"] == "accepted"
    assert accepted["order_no"] is not None
    # 重复上报只允许增加去重计数
    second = ingest(client)
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert second.json()["duplicate_count"] == 1

    factory = make_session_factory(make_engine(database_url))
    with factory() as db:
        # 表级行数核对用于捕捉只在接口层去重、数据库仍多写的偏差
        assert db.query(TelemetryMessage).count() == 1
        assert db.query(MaintenanceOrder).count() == 1
        dedup = db.query(SyncDedup).one()
        assert dedup.duplicate_count == 1
        order = db.query(MaintenanceOrder).one()
        assert order.fault_level == "high"
        assert (
            json.loads(db.query(TelemetryMessage).one().protection_events_json)[0]["type"]
            == "ground_fault"
        )

    # 工单需能反查固件版本与消息ID，便于现场定位对应设备
    login(client, "ops")
    orders = client.get("/api/orders")
    assert orders.status_code == 200
    assert orders.json()[0]["firmware_version"] == "0.1.0"
    assert orders.json()[0]["message_id"] == "msg-001"
    assert (
        client.post("/api/orders", json={"telemetry_id": accepted["telemetry_id"]}).status_code
        == 409
    )
    dedup_status = client.get("/api/telemetry/dedup", params={"message_id": "msg-001"})
    assert dedup_status.status_code == 200
    assert dedup_status.json()["duplicate_count"] == 1


def test_unique_constraint_blocks_duplicate_telemetry_row(database_url: str) -> None:
    factory = make_session_factory(make_engine(database_url))
    with factory() as db:
        site = db.query(Site).one()
        base = {
            "device_id": "A-02",
            "message_id": "msg-002",
            "firmware_version": "0.1.0",
            "sequence": 1,
            "site_id": site.id,
            "total_power_kw": Decimal("6.50"),
            "protection_events_json": "[]",
            "received_at": utc_now(),
        }
        db.add(TelemetryMessage(**base))
        db.commit()
        # 绕过接口直接写库也必须被唯一索引挡住
        db.add(TelemetryMessage(**base))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_manual_order_and_sequential_transition(client: TestClient) -> None:
    second = ingest(client, message_id="msg-003", sequence=3, protection_events=[])
    telemetry_id = second.json()["telemetry_id"]
    assert second.json()["order_no"] is None
    # 无保护事件的遥测由运维手动建单，默认等级为低
    login(client, "ops")
    created = client.post("/api/orders", json={"telemetry_id": telemetry_id})
    assert created.status_code == 201
    assert created.json()["fault_level"] == "low"
    assert client.post("/api/orders", json={"telemetry_id": telemetry_id}).status_code == 409

    # 越级关闭、结论过短与合法顺序流转依次验证
    order_id = created.json()["id"]
    assert (
        client.patch(
            f"/api/orders/{order_id}", json={"status": "completed", "resolution": "现场复查完毕"}
        ).status_code
        == 409
    )
    assert client.patch(f"/api/orders/{order_id}", json={"status": "processing"}).status_code == 200
    assert (
        client.patch(
            f"/api/orders/{order_id}", json={"status": "completed", "resolution": "短"}
        ).status_code
        == 422
    )
    closed = client.patch(
        f"/api/orders/{order_id}",
        json={"status": "completed", "resolution": "更换接地线缆后复测通过", "assignee": "ops"},
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "completed"
    assert closed.json()["resolution"] == "更换接地线缆后复测通过"


def test_contract_validation_permissions_and_ui(client: TestClient) -> None:
    # 契约越界、越权与时间范围错误都应有明确失败响应
    assert (
        ingest(
            client, protection_events=[{"level": "critical", "type": "ground_fault"}]
        ).status_code
        == 422
    )
    assert (
        ingest(client, protection_events=[{"level": "high", "type": "unknown"}]).status_code == 422
    )
    assert ingest(client, site_code="SITE-B").status_code == 404
    assert client.get("/api/telemetry").status_code == 401
    login(client, "owner")
    assert client.get("/api/telemetry").status_code == 403
    assert client.get("/api/orders").status_code == 403
    client.post("/api/auth/logout")
    login(client, "ops")
    assert (
        client.get(
            "/api/telemetry", params={"start": "2026-12-31T00:00:00", "end": "2026-12-30T00:00:00"}
        ).status_code
        == 422
    )
    assert client.get("/api/telemetry", params={"level": "critical"}).status_code == 422
    assert client.get("/api/telemetry").json() == []
    # 固件链路接入后两项开关按交付态默认开启，回滚由环境变量单独关闭
    assert client.get("/api/features").json() == {"auto_dispatch": True, "cloud_sync": True}
    for page, marker in (("/telemetry.html", "所选条件下无遥测记录"), ("/orders.html", "暂无工单")):
        res = client.get(page)
        assert res.status_code == 200
        assert marker in res.text
