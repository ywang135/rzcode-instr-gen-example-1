#!/usr/bin/env bash
# 交付冒烟：固件构建与 ztest、云端迁移与测试、服务启动、核心业务链路与落库核对
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLOUD="$ROOT/cloud"
APP_PORT="${SMOKE_APP_PORT:-18011}"
APP_URL="http://127.0.0.1:${APP_PORT}"
TMP_DIR="$(mktemp -d)"
DB_FILE="$TMP_DIR/e2e.db"
ZTEST_LOG="$TMP_DIR/ztest.log"
PYTEST_LOG="$TMP_DIR/pytest.log"
SUMMARY="$TMP_DIR/summary.txt"
APP_PID=""

cleanup() {
  if [ -n "$APP_PID" ]; then kill "$APP_PID" 2>/dev/null || true; wait "$APP_PID" 2>/dev/null || true; fi
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

pass() {
  echo "PASS $1" | tee -a "$SUMMARY"
}

echo "STEP 1 固件构建与全链路 ztest"
if [ "${SKIP_FIRMWARE:-0}" = "1" ]; then
  pass "固件构建与 ztest 已按 SKIP_FIRMWARE=1 跳过"
else
  bash "$ROOT/scripts/hedian_west.sh" build -b native_sim/native/64 firmware -d build/native_sim >/dev/null
  bash "$ROOT/scripts/hedian_west.sh" build -b native_sim/native/64 firmware/tests -d build/native_sim_tests >/dev/null
  bash "$ROOT/scripts/hedian_west.sh" run ./build/native_sim_tests/zephyr/zephyr.exe > "$ZTEST_LOG"
  grep -q "PROJECT EXECUTION SUCCESSFUL" "$ZTEST_LOG"
  pass "固件构建与 ztest 通过"
fi

echo "STEP 2 云端迁移、静态检查与单元测试"
export SESSION_SECRET="e2e-smoke-session-secret-value"
export DATABASE_URL="sqlite:///${DB_FILE}"
export SEED_ADMIN_PASSWORD="E2e-Admin-2026"
export SEED_OWNER_PASSWORD="E2e-Owner-2026"
export SEED_OPS_PASSWORD="E2e-Ops-2026"
export LOG_LEVEL=WARNING
(cd "$CLOUD" && uv run alembic upgrade head >/dev/null)
(cd "$CLOUD" && uv run alembic check >/dev/null)
(cd "$CLOUD" && uv run pytest -q > "$PYTEST_LOG")
(cd "$CLOUD" && uv run ruff check . >/dev/null && uv run ruff format --check . >/dev/null)
tail -1 "$PYTEST_LOG"
pass "云端迁移、静态检查与 pytest 通过"

echo "STEP 3 种子数据与云端服务启动"
(cd "$CLOUD" && uv run python -m backend.seed >/dev/null)
(cd "$CLOUD" && exec uv run uvicorn backend.main:app --host 127.0.0.1 --port "$APP_PORT") >/dev/null 2>&1 &
APP_PID=$!
for _ in $(seq 1 60); do
  if curl -fsS "$APP_URL/health" >/dev/null 2>&1; then break; fi
  sleep 0.25
done
curl -fsS "$APP_URL/health"
echo
pass "云端服务就绪"

echo "STEP 4~7 核心业务链路与落库核对"
python3 - "$APP_URL" "$DB_FILE" <<'PY' | tee -a "$SUMMARY"
import http.cookiejar
import json
import sqlite3
import sys
import urllib.error
import urllib.request
from decimal import Decimal

app_url, db_file = sys.argv[1], sys.argv[2]
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def call(method, path, body=None, headers=None, expect=200):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        app_url + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with opener.open(req, timeout=10) as res:
            code, raw = res.status, res.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        code, raw = exc.code, exc.read().decode("utf-8")
    assert code == expect, (method, path, code, expect, raw[:300])
    return json.loads(raw) if raw else {}


def text(path):
    with opener.open(app_url + path, timeout=10) as res:
        assert res.status == 200, (path, res.status)
        return res.read().decode("utf-8")


def login(username, password):
    call("POST", "/api/auth/logout")
    call("POST", "/api/auth/login", {"username": username, "password": password})


assert call("GET", "/health") == {"status": "ok"}
flags = call("GET", "/api/features")
assert flags == {"auto_dispatch": True, "cloud_sync": True}, flags
for page in ("/index.html", "/capacity.html", "/requests.html", "/telemetry.html", "/orders.html"):
    assert "<title>" in text(page), page
assert 'id="syncLink"' in text("/telemetry.html")
print("PASS 交付开关开启，UI-01~UI-06 入口与同步状态入口可用")

login("admin", "E2e-Admin-2026")
snapshot = call("GET", "/api/sites/SITE-A/capacity")
assert snapshot["snapshot_version"] == 1, snapshot
chargers = [
    {"code": "A-01", "rated_kw": "7.00"},
    {"code": "A-02", "rated_kw": "11.00"},
    {"code": "A-03", "rated_kw": "7.00"},
    {"code": "A-04", "rated_kw": "11.00", "status": "locked"},
]
updated = call(
    "PUT",
    "/api/sites/SITE-A/capacity",
    {
        "transformer_limit_kw": "60.00",
        "snapshot_version": snapshot["snapshot_version"],
        "chargers": chargers,
    },
)
assert Decimal(str(updated["transformer_limit_kw"])) == Decimal("60.00")
assert Decimal(str(updated["remaining_kw"])) == Decimal("60.00")
assert Decimal(str(updated["active_power_kw"])) == Decimal("0.00")
assert updated["snapshot_version"] == 2
assert sum(Decimal(str(item["rated_kw"])) for item in updated["chargers"]) <= Decimal("60.00")
print("PASS 容量 60.00 kW 与桩群档案生效，在充总功率未越限")

login("owner", "E2e-Owner-2026")
first = call(
    "POST",
    "/api/requests",
    {"target_kwh": "20.000", "charger_code": "A-01"},
    headers={"Idempotency-Key": "e2e-001"},
    expect=201,
)
second = call(
    "POST",
    "/api/requests",
    {"target_kwh": "30.000", "charger_code": "A-02"},
    headers={"Idempotency-Key": "e2e-002"},
    expect=201,
)
again = call(
    "POST",
    "/api/requests",
    {"target_kwh": "20.000", "charger_code": "A-01"},
    headers={"Idempotency-Key": "e2e-001"},
    expect=200,
)
assert again["request_no"] == first["request_no"]
queue = call("GET", "/api/sites/SITE-A/requests")
assert [item["request_no"] for item in queue] == [first["request_no"], second["request_no"]]
assert [item["queue_position"] for item in queue] == [1, 2]
for item in queue:
    reason = json.loads(item["reason_json"])
    assert reason["auto_dispatch"] is True, reason
    assert reason["snapshot_version"] == 2, reason
print("PASS 2 条请求排队、幂等复用与自动分配决策留痕")

telemetry = {
    "device_id": "A-01",
    "message_id": "e2e-msg-001",
    "firmware_version": "0.1.0",
    "sequence": 1,
    "site_code": "SITE-A",
    "session_id": "E2E-SESSION",
    "total_power_kw": "25.00",
    "protection_events": [{"level": "high", "type": "ground_fault"}],
}
accepted = call("POST", "/api/telemetry", telemetry)
assert accepted["status"] == "accepted" and accepted["order_no"]
duplicate = call("POST", "/api/telemetry", telemetry)
assert duplicate["status"] == "duplicate" and duplicate["duplicate_count"] == 1

login("ops", "E2e-Ops-2026")
assert call("GET", "/api/telemetry/dedup?message_id=e2e-msg-001")["duplicate_count"] == 1
orders = call("GET", "/api/orders")
assert len(orders) == 1 and orders[0]["fault_level"] == "high"
order_id = orders[0]["id"]
call("PATCH", f"/api/orders/{order_id}", {"status": "completed", "resolution": "短"}, expect=409)
call("PATCH", f"/api/orders/{order_id}", {"status": "processing"})
call("PATCH", f"/api/orders/{order_id}", {"status": "completed", "resolution": "短"}, expect=422)
closed = call(
    "PATCH",
    f"/api/orders/{order_id}",
    {"status": "completed", "resolution": "现场复测接地恢复正常"},
)
assert closed["status"] == "completed"
actions = {item["action"] for item in call("GET", "/api/audit")}
assert {"capacity.update", "order.status_change"} <= actions, actions
print("PASS 遥测受理与去重、高等级工单顺序流转与审计留痕")

conn = sqlite3.connect(db_file)
counts = {
    table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    for table in (
        "charge_requests",
        "dispatch_decisions",
        "telemetry_messages",
        "sync_dedup",
        "maintenance_orders",
        "audit_logs",
    )
}
limit_kw = Decimal(str(conn.execute("SELECT transformer_limit_kw FROM sites").fetchone()[0]))
rated_total = Decimal(
    str(conn.execute("SELECT COALESCE(SUM(rated_kw), 0) FROM chargers").fetchone()[0])
)
reported_kw = Decimal(
    str(conn.execute("SELECT COALESCE(SUM(total_power_kw), 0) FROM telemetry_messages").fetchone()[0])
)
dedup_count = conn.execute("SELECT duplicate_count FROM sync_dedup").fetchone()[0]
order_status = conn.execute("SELECT status FROM maintenance_orders").fetchone()[0]
conn.close()
assert counts["charge_requests"] == 2, counts
assert counts["dispatch_decisions"] == 2, counts
assert counts["telemetry_messages"] == 1 and dedup_count == 1, counts
assert counts["maintenance_orders"] == 1 and order_status == "completed", counts
assert counts["audit_logs"] >= 3, counts
assert limit_kw == Decimal("60.00") and rated_total <= limit_kw and reported_kw <= limit_kw
print("PASS 落库行数、去重计数、工单状态与 60.00 kW 容量约束一致")
PY

echo "STEP 8 PASS 汇总"
echo "PASS 汇总: $(wc -l < "$SUMMARY" | tr -d ' ') 项全部通过"
