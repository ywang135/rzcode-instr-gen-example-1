# 验收用例

- 软件名称：衡电社区充电桩有序充电控制软件
- 版本：V1.0
- 文档状态：已确认（方案）；提交计划 `status` 为「草稿」
- 关联文档：[01-software-overview.md](01-software-overview.md)、[03-ui-design.md](03-ui-design.md)、[04-database-design.md](04-database-design.md)、[06-git-commit-plan.json](06-git-commit-plan.json)

## 1. 验收总览

验收用例编号 `AC-01`~`AC-12`，覆盖从骨架、核心算法、接口、界面、迁移到最终交付冒烟的完整链路。实际结果记录在 `docs/development-progress.md` 与 `docs/quality-report.md`（质检阶段生成），本文件只写预期结果。

| 编号 | 用例名称 | 关联功能与提交 | 优先级 | 验证层级 |
| --- | --- | --- | --- | --- |
| AC-01 | 固件骨架与 native_sim 仿真 | F03，C01 | 高 | 构建/单元 |
| AC-02 | 云端骨架、登录与 M01 迁移 | F01，C02 | 高 | 接口/迁移/UI |
| AC-03 | 桩群与容量配置约束 | F01，C03 | 高 | 接口/迁移/UI |
| AC-04 | 会话状态机与公平队列重建 | F03、F05，C04 | 高 | 单元 |
| AC-05 | 动态功率分配可复现与不越限 | F04 / IN-01，C05 | 高 | 单元 |
| AC-06 | 云端请求与分派决策留痕 | F02、F04、F05，C06 | 高 | 接口/迁移/UI |
| AC-07 | 分级保护与掉电续充 | F06 / IN-03，C07 | 高 | 单元 |
| AC-08 | 会话与保护异常输入负向场景 | F03、F06，C07 | 中 | 单元 |
| AC-09 | 遥测幂等去重与工单记录 | F07 / IN-04，C08 | 高 | 接口/迁移/UI |
| AC-10 | 断网重放与队列重建联调 | F05、F07 / IN-02、IN-04，C09 | 高 | 单元/端到端 |
| AC-11 | 运维监控台与审计记录 | F08，C10 | 中 | UI/迁移 |
| AC-12 | 功能开关打开与交付 smoke test | F01~F08，C11、C12 | 高 | 端到端 |

## 2. AC-01 固件骨架与 native_sim 仿真

- 前置条件：本机已安装 cmake 4.3.2、clang 21；C01 已核验并准备 Zephyr SDK 或选择 `native_sim` 目标。
- 测试数据：`west.yml` 清单、最小 `prj.conf`、空会话状态机桩与 1 个 ztest 用例。
- 操作步骤：在 Linux 或封装容器中执行 `west build -b native_sim/native/64 firmware -d build/native_sim`、`west build -b native_sim/native/64 firmware/tests -d build/native_sim_tests` 与 `bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe`。
- 预期结果：两条构建命令退出码均为 0；生成 `zephyr/zephyr.exe`；ztest 输出 `SUITE PASS - 100.00% [session_sm]` 与 `PROJECT EXECUTION SUCCESSFUL`；构建日志中无未定义符号。

## 3. AC-02 云端骨架、登录与 M01 迁移

- 前置条件：`cloud/` 已执行 `uv sync`，`DATABASE_URL` 指向临时测试库。
- 测试数据：种子用户 `admin` / 测试口令、`owner` / 测试口令、`ops` / 测试口令。
- 操作步骤：执行 `uv run alembic upgrade head`，启动 uvicorn，请求 `GET /health`，以 `admin` 调用 `POST /api/auth/login`，再以错误口令登录一次。
- 预期结果：迁移创建 `users` 表且角色 CHECK 生效；`/health` 返回 `200 {"status":"ok"}`；正确登录返回 `200` 与 HttpOnly 会话 Cookie；错误登录返回 `401` 且响应体不含具体失败原因；`users.password_hash` 不含明文口令。

## 4. AC-03 桩群与容量配置约束

- 前置条件：AC-02 通过，已以物业管理员身份登录。
- 测试数据：站点 `SITE-A` 容量 120.00 kW；桩 `A-01` 额定 7.00 kW、`A-02` 额定 11.00 kW；非法用例 `transformer_limit_kw=10`、`rated_kw=200`。
- 操作步骤：`PUT /api/sites/SITE-A/capacity` 依次提交合法与非法容量；以业主身份重复提交合法容量；查看 UI-02 概况卡。
- 预期结果：合法更新返回 `200` 且 `snapshot_version` 加 1；非法值返回 `422` 并保留旧快照；业主角色返回 `403`；UI-02 显示「剩余可分配功率」与最新版本号。

## 5. AC-04 会话状态机与公平队列重建

- 前置条件：AC-01 通过，C04 已实现 `firmware/src/session/` 与 `firmware/src/queue/`。
- 测试数据：请求 R1（T0 普通）、R2（T0+1min 普通）、R3（T0+2min 紧急且已审批）、队列超时阈值 30 min、断网前队列快照 `[R1,R2,R3]`。
- 操作步骤：ztest 注入「待机 → 直接充电」越级事件；按规则重建队列；模拟断网 5 min 后用同一快照与云端序号合并重建。
- 预期结果：越级迁移返回 `-EPERM` 且状态不变；正常重建顺序为 `R3,R1,R2`（紧急插队在前，其余先到先充）；断网重建后顺序一致且无请求丢失；超时请求被移到队尾并记录重排原因。

## 6. AC-05 动态功率分配可复现与不越限

- 前置条件：AC-04 通过，C05 已实现 `firmware/src/power_allocator/` 且 `FEATURE_AUTO_DISPATCH=false`。
- 测试数据：站点容量上限 30.00 kW；4 台桩额定功率 7.00 kW，当前阶段分别为恒流/恒压，排队次序 R1~R4。
- 操作步骤：ztest 以相同输入连续调用 `pa_compute_quota()` 两次；将容量上限改为 15.00 kW 再调用一次；读取 `reason_json` 明细。
- 预期结果：两次相同输入输出的各桩配额完全一致，理由明细逐字段一致；所有输出满足 `sum(quota_kw) <= transformer_limit_kw`（30.00 与 15.00 两档均成立）；恒压阶段桩按规则降额；配额为 0 的桩带明确淘汰理由。

## 7. AC-06 云端请求与分派决策留痕

- 前置条件：AC-03 通过，C06 已执行 M03 迁移，`FEATURE_AUTO_DISPATCH=false`。
- 测试数据：业主 `owner` 提交 `target_kwh=20` 的充电请求，携带 `Idempotency-Key=idem-001`；重复提交同一键一次；紧急标记未审批与已审批各一次。
- 操作步骤：调用 `POST /api/requests` 两次；物业调用紧急审批接口；查询 `GET /api/requests/{request_id}` 与 `dispatch_decisions` 表。
- 预期结果：首次返回 `201` 与排队序号；重复提交返回同一 `request_no` 且不新增记录；未审批紧急标记不参与插队；审批后 `urgent_approved=1` 且队列序号重排；`dispatch_decisions` 保留决策理由 JSON 且 `snapshot_version` 与容量配置一致。

## 8. AC-07 分级保护与掉电续充

- 前置条件：AC-04 通过，C07 已实现 `firmware/src/protection/` 且 `FEATURE_PROTECTION=false`。
- 测试数据：过流 1.15 倍阈值（中等级）、过温 1.05 倍阈值（高等级）、接地异常（高等级）、掉电现场快照、恢复后容量快照。
- 操作步骤：ztest 依次注入三类异常；在中等级动作后注入掉电与恢复上电事件；尝试在停机锁定状态下直接启充。
- 预期结果：过流触发降功率而非停机，过温与接地触发停机锁定并生成保护事件；掉电现场双缓冲校验通过，恢复后按安全校验结果续充且不超过原配额；锁定状态下直接启充返回 `-EPERM`；桩端不提供越权恢复入口。

## 9. AC-08 会话与保护异常输入负向场景

- 前置条件：AC-07 通过。
- 测试数据：`target_kwh=0`、`target_kwh=200`、非法消息 ID、损坏的掉电现场快照。
- 操作步骤：ztest 分别传入上述非法输入并调用对应会话与保护函数。
- 预期结果：非法电量返回 `-EINVAL` 且状态不变；损坏现场快照拒绝续充并进入安全停机；所有负向场景均有错误码日志且无越权动作。

## 10. AC-09 遥测幂等去重与工单记录

- 前置条件：AC-02 通过，C08 已执行 M04 迁移，`FEATURE_CLOUD_SYNC=false`。
- 测试数据：遥测消息 `device_id=A-01`、`message_id=msg-001`、`firmware_version=0.1.0`、`sequence=1`、`total_power_kw=6.50`、`protection_events=[{"level":"high","type":"ground_fault"}]`。
- 操作步骤：调用 `POST /api/telemetry` 提交同一消息两次；以运维工程师调用 `GET /api/orders` 与 `POST /api/orders` 创建工单，再重复创建一次。
- 预期结果：首次返回 `200` 且写入 `telemetry_messages` 与一条 `high` 等级工单；重复提交返回 `200` 且 `sync_dedup.duplicate_count=1`，遥测主表与工单表均不新增行；工单可反查 `firmware_version`；重复建单返回 `409`。

## 11. AC-10 断网重放与队列重建联调

- 前置条件：AC-09 通过，C09 已实现固件 MQTT 重放与本地队列快照。
- 测试数据：断网期间 3 条遥测（sequence 1~3，其中 sequence 2 重复入队一次）、断网前队列快照 `[R1,R2,R3]`、本地 Mosquitto 2.1.4 运行在 `127.0.0.1:1883`。
- 操作步骤：执行 `bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe` 由 ztest 模拟断网入队与重连重放；执行 `bash scripts/replay_smoke.sh` 启动 Mosquitto 容器与云端服务，订阅并发布 4 条消息（含 1 次重复）后转发至 `/api/telemetry` 并核对落库与队列记录。
- 预期结果：固件按 sequence 递增重放且重连后本地队列清空；云端仅落库 3 条遥测，重复的那条记入 `sync_dedup`；队列重建顺序与断网前一致，无请求丢失。

## 12. AC-11 运维监控台与审计记录

- 前置条件：AC-09 通过，C10 已执行 M05 迁移。
- 测试数据：2 条遥测、1 条保护事件、1 条工单、1 次容量配置变更。
- 操作步骤：以运维工程师登录并访问 UI-04、UI-05，按站点与时间筛选遥测，将工单从 `pending` 流转为 `processing` 再 `completed`，尝试从 `pending` 直接跳到 `completed`，查看审计记录。
- 预期结果：UI-04 显示固件版本、消息 ID 与去重提示；UI-05 显示工单列表与处理结论；越级流转返回 `409` 且状态不变；`audit_logs` 记录容量变更与工单状态变更，含操作人、动作、目标与时间。

## 13. AC-12 功能开关打开与交付 smoke test

- 前置条件：AC-01~AC-11 全部通过；C11、C12 已把 `FEATURE_AUTO_DISPATCH`、`FEATURE_PROTECTION`、`FEATURE_CLOUD_SYNC` 默认值改为 `true`。
- 测试数据：站点容量 60.00 kW、3 台桩、2 条充电请求、1 条带保护事件的遥测。
- 操作步骤：执行 `bash scripts/hedian_west.sh build -b native_sim/native/64 firmware -d build/native_sim`、`bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests`、`bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe`、`uv run alembic upgrade head`、`uv run pytest`，最后运行 `bash scripts/smoke_e2e.sh`（脚本内部启动 uvicorn 并执行核心流程，退出时清理临时库与进程；无 Docker 时可用 `SKIP_FIRMWARE=1` 只跑云端部分）。
- 预期结果：全部命令退出码为 0；`GET /api/features` 返回 `auto_dispatch=true` 与 `cloud_sync=true`；UI-01~UI-06 入口可用且同步状态入口不再隐藏；完整流程「容量配置 → 提交请求 → 排队与自动分配 → 遥测上报与去重 → 保护事件与工单 → 审计记录」可观察并落库；总功率不超过 60.00 kW；脚本输出各步骤 PASS 汇总，末尾为 8 项全部通过。
