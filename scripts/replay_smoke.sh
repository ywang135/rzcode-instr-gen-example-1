#!/usr/bin/env bash
# 断网重放联调：Mosquitto 2.1.4 容器 + 云端遥测接口，验证4次上报仅落库3条遥测
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLOUD="$ROOT/cloud"
CONTAINER="hedian-mosquitto"
PORT=1883
APP_PORT=18010
APP_URL="http://127.0.0.1:${APP_PORT}"
TMP_DIR="$(mktemp -d)"
DB_FILE="$TMP_DIR/replay.db"
CAPTURE="$TMP_DIR/captured.jsonl"
APP_PID=""
MOSQUITTO_STARTED=0

cleanup() {
  if [ -n "$APP_PID" ]; then kill "$APP_PID" 2>/dev/null || true; wait "$APP_PID" 2>/dev/null || true; fi
  if [ "$MOSQUITTO_STARTED" -eq 1 ]; then docker rm -f "$CONTAINER" >/dev/null 2>&1 || true; fi
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

echo "STEP 1 启动 Mosquitto 2.1.4"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" -p "${PORT}:1883" eclipse-mosquitto:2 >/dev/null
MOSQUITTO_STARTED=1
for _ in $(seq 1 30); do
  if docker exec "$CONTAINER" mosquitto_pub -h 127.0.0.1 -t hedian/health -m ready >/dev/null 2>&1; then break; fi
  sleep 0.3
done
docker exec "$CONTAINER" mosquitto_pub -h 127.0.0.1 -t hedian/health -m ready
echo "PASS Mosquitto 就绪"

echo "STEP 2 准备云端服务与干净数据库"
export SESSION_SECRET="replay-smoke-session-secret-value"
export DATABASE_URL="sqlite:///${DB_FILE}"
export SEED_ADMIN_PASSWORD="Replay-Admin-2026"
export SEED_OWNER_PASSWORD="Replay-Owner-2026"
export SEED_OPS_PASSWORD="Replay-Ops-2026"
export LOG_LEVEL=WARNING
(cd "$CLOUD" && uv run alembic upgrade head >/dev/null && uv run python -m backend.seed >/dev/null)
(cd "$CLOUD" && exec uv run uvicorn backend.main:app --host 127.0.0.1 --port "$APP_PORT") >/dev/null 2>&1 &
APP_PID=$!
for _ in $(seq 1 60); do
  if curl -fsS "$APP_URL/health" >/dev/null 2>&1; then break; fi
  sleep 0.25
done
curl -fsS "$APP_URL/health"
echo
echo "PASS 云端服务就绪"

echo "STEP 3 订阅遥测主题并发布4条消息(含1条重复)"
docker exec "$CONTAINER" mosquitto_sub -h 127.0.0.1 -t 'hedian/v1/telemetry/#' -C 4 -W 20 > "$CAPTURE" &
SUB_PID=$!
sleep 0.5
TOPIC="hedian/v1/telemetry/SITE-A/A-01"
PREFIX='{"device_id":"A-01","message_id":"msg-001","firmware_version":"0.1.0","sequence":1,"site_code":"SITE-A","session_id":"INIT-SESSION","total_power_kw":"6.50","protection_events":[]}'
HIGH='{"device_id":"A-01","message_id":"msg-002","firmware_version":"0.1.0","sequence":2,"site_code":"SITE-A","session_id":"INIT-SESSION","total_power_kw":"6.50","protection_events":[{"level":"high","type":"ground_fault"}]}'
LAST='{"device_id":"A-01","message_id":"msg-003","firmware_version":"0.1.0","sequence":3,"site_code":"SITE-A","session_id":"INIT-SESSION","total_power_kw":"6.50","protection_events":[]}'
for payload in "$PREFIX" "$HIGH" "$HIGH" "$LAST"; do
  docker exec "$CONTAINER" mosquitto_pub -h 127.0.0.1 -t "$TOPIC" -m "$payload"
done
wait "$SUB_PID"
test "$(wc -l < "$CAPTURE" | tr -d ' ')" -eq 4
echo "PASS 订阅收到4条消息"

echo "STEP 4 转发到云端遥测接口"
python3 - "$CAPTURE" "$APP_URL" <<'PY'
import json, sys, urllib.request

capture, app_url = sys.argv[1], sys.argv[2]
lines = [line.strip() for line in open(capture, encoding="utf-8") if line.strip()]
statuses = []
for line in lines:
    payload = json.loads(line)
    req = urllib.request.Request(
        app_url + "/api/telemetry",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        statuses.append(json.load(res)["status"])
assert statuses == ["accepted", "accepted", "duplicate", "accepted"], statuses
print("PASS 遥测受理状态", statuses)
PY

echo "STEP 5 核对落库结果"
python3 - "$DB_FILE" <<'PY'
import sqlite3, sys

conn = sqlite3.connect(sys.argv[1])
telemetry = conn.execute("SELECT message_id, sequence FROM telemetry_messages ORDER BY sequence").fetchall()
dedup = conn.execute("SELECT message_id, duplicate_count FROM sync_dedup").fetchall()
orders = conn.execute("SELECT fault_level FROM maintenance_orders").fetchall()
conn.close()
assert telemetry == [("msg-001", 1), ("msg-002", 2), ("msg-003", 3)], telemetry
assert dedup == [("msg-001", 0), ("msg-002", 1), ("msg-003", 0)], dedup
assert orders == [("high",)], orders
print("PASS 遥测3条、去重计数1、工单1条")
PY
echo "PASS 断网重放联调完成"
