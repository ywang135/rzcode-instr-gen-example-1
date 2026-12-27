# 整体架构设计

- 软件名称：衡电社区充电桩有序充电控制软件
- 版本：V1.0
- 文档状态：已确认（方案）；提交计划 `status` 为「草稿」
- 关联文档：[01-software-overview.md](01-software-overview.md)、[03-ui-design.md](03-ui-design.md)、[04-database-design.md](04-database-design.md)、[05-development-standards.md](05-development-standards.md)、[06-git-commit-plan.json](06-git-commit-plan.json)、[07-acceptance-cases.md](07-acceptance-cases.md)

## 1. 架构总览

系统由设备端 Zephyr 控制固件、本地 MQTT 代理与云端运维后台三部分组成。固件负责毫秒级功率控制、排队执行、保护动作与本地续充；云端负责档案配置、请求受理、配额决策留痕、遥测去重与运维工单；Mosquitto 仅承担消息传输。

```mermaid
flowchart LR
    subgraph Device[设备端 Zephyr RTOS 4.5.0]
        UI06[桩端显示与按键 UI-06]
        SM[会话状态机 F03]
        Q[公平队列 F05]
        PA[动态功率分配 F04 IN-01]
        PR[分级保护与续充 F06 IN-03]
        TM[遥测编码 F07 IN-04]
        MQTT_C[Zephyr MQTT 客户端]
    end
    subgraph Broker[本地消息代理]
        MOS[Eclipse Mosquitto 2.1.4]
    end
    subgraph Cloud[云端运维后台 FastAPI]
        API[REST API 与鉴权]
        SCH[容量与决策服务 F01/F04]
        QS[云端队列服务 F05]
        OPS[遥测去重与工单 F07 IN-04]
        WEB[原生 HTML/JS 运维界面 UI-01~UI-05]
        DB[(SQLite 3 + SQLAlchemy/Alembic)]
    end
    UI06 --> SM
    SM --> Q --> PA --> PR --> TM --> MQTT_C
    MQTT_C <--> MOS <--> OPS
    API --> SCH --> DB
    API --> QS --> DB
    API --> OPS --> DB
    WEB --> API
    SCH --> MOS
    QS --> MOS
```

**通信边界**：设备端与云端不直接访问彼此数据库；所有跨进程数据交换经 MQTT 主题完成，云端配置下发与设备遥测上报使用不同主题前缀，避免回环。

## 2. 分层与模块

| 层 | 目录 | 职责 | 输入输出 | 依赖方向 |
| --- | --- | --- | --- | --- |
| 设备端驱动适配 | `firmware/boards/`、`firmware/src/hal/` | Devicetree 板卡差异、ADC 采样、继电器/显示驱动 | 硬件采样值、开关指令 | 仅依赖 Zephyr 驱动 API，可整体替换板卡 |
| 设备端领域逻辑 | `firmware/src/queue/`、`power_allocator/`、`protection/`、`session/` | 公平队列、动态功率分配、分级保护、会话状态机 | 容量快照、请求事件、采样值 | 不依赖具体硬件与 MQTT，可在 `native_sim` 独立测试 |
| 设备端通信 | `firmware/src/telemetry/`、`firmware/src/mqtt_client/` | 遥测消息编码、本地离线队列、重连重放 | 会话事件、保护事件、消息 ID | 依赖领域逻辑输出，不反向调用 |
| 云端接口层 | `cloud/backend/routers/` | HTTP 路由、请求校验、会话鉴权与 RBAC | HTTP 请求/响应 | 依赖服务层 |
| 云端服务层 | `cloud/backend/scheduler/`、`queue/`、`ops/` | 容量计算、决策留痕、队列重建与合并、遥测去重与工单 | 领域实体、MQTT 消息 | 依赖仓储层与 MQTT 客户端 |
| 云端数据层 | `cloud/backend/models/`、`cloud/backend/repositories/`、`cloud/migrations/` | ORM 映射、事务、Alembic 迁移 | 数据库记录 | 仅被服务层调用 |
| 云端界面层 | `cloud/frontend/` | 运维监控台与表单页面 | API JSON | 仅调用 REST API |

## 3. 项目目录结构

```text
衡电社区充电桩有序充电控制软件/
├── INSTRUCTIONS.md
├── docs/
│   ├── 01-software-overview.md
│   ├── 02-architecture.md
│   ├── 03-ui-design.md
│   ├── 04-database-design.md
│   ├── 05-development-standards.md
│   ├── 06-git-commit-plan.json
│   ├── 07-acceptance-cases.md
│   ├── development-progress.md
│   └── quality-report.md          # 质检阶段生成
├── firmware/                      # 王屹负责
│   ├── west.yml                   # Zephyr 与模块清单
│   ├── CMakeLists.txt
│   ├── prj.conf
│   ├── boards/                    # 板卡 overlay 与 pins
│   ├── src/
│   │   ├── main.c
│   │   ├── hal/
│   │   ├── session/
│   │   ├── queue/
│   │   ├── power_allocator/
│   │   ├── protection/
│   │   ├── telemetry/
│   │   └── mqtt_client/
│   ├── include/                   # 公开头文件与契约常量
│   └── tests/                     # ztest 单元测试
├── cloud/                         # 朱思玛负责
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── cloudbaserc.json.example   # 仅示例键名，不含真实秘密
│   ├── backend/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── deps.py
│   │   ├── models/
│   │   ├── repositories/
│   │   ├── routers/
│   │   ├── scheduler/
│   │   ├── queue/
│   │   └── ops/
│   ├── migrations/versions/       # Alembic 分阶段迁移
│   ├── frontend/
│   │   ├── index.html
│   │   ├── css/
│   │   └── js/
│   └── tests/
└── scripts/
    └── smoke_e2e.sh               # 最终交付端到端冒烟脚本
```

## 4. 交互与数据流

### 4.1 充电请求到配额下发

1. 业主通过社区终端或物业后台提交充电请求（`POST /api/requests`），进入 `cloud/backend/queue/`，按 `F05` 规则生成排队序号并持久化。
2. 云端将容量快照与队列指令发布到 `hedian/v1/commands/{site_id}`，消息体含 `snapshot_version` 与 `request_id` 用于幂等。
3. 固件在 `firmware/src/mqtt_client/` 接收后写入本地队列快照，由 `firmware/src/queue/` 按同一规则重建顺序。
4. `firmware/src/power_allocator/` 按 `IN-01` 过滤与加权打分输出每桩配额与理由，经 `firmware/src/session/` 执行状态迁移并驱动 `hal` 限流。

### 4.2 遥测上报与工单闭环

1. `firmware/src/telemetry/` 构造固定消息结构：`device_id`、`firmware_version`、`message_id`、`sequence`、`timestamp`、`session_id`、`metrics`、`protection_events`。
2. 经 MQTT 发布到 `hedian/v1/telemetry/{site_id}/{device_id}`；弱网时暂存本地环形队列，恢复后按 `sequence` 重放。
3. 云端 `cloud/backend/ops/` 以 `(device_id, message_id)` 唯一约束去重；检测保护事件时生成运维工单并关联遥测记录与固件版本。

### 4.3 关键接口契约

| 方法 | 路径/函数 | 请求要点 | 响应与错误 | 幂等与认证 |
| --- | --- | --- | --- | --- |
| POST | `/api/auth/login` | `username`、`password` | `200` 会话 Cookie；`401` 凭据错误 | 会话 Cookie + bcrypt，不记录密码 |
| GET/PUT | `/api/sites/{site_id}/capacity` | `transformer_limit_kw`、各桩 `rated_kw` | `200` 配置快照；`422` 越限或非法值；`403` 非物业管理员 | 以 `snapshot_version` 乐观并发 |
| POST | `/api/requests` | `owner_ref`、`charger_id`、`target_kwh`、`urgent` | `201` 请求与排队序号；`409` 容量冲突；`422` 参数错误 | `Idempotency-Key` 防重提交 |
| GET | `/api/requests/{request_id}` | 请求编号 | `200` 排队序号、配额与理由明细；`404` 不存在 | 仅业主本人与物业/运维角色可见 |
| POST | `/api/telemetry` | 遥测消息契约（见 4.2） | `200` 已接收/重复；`422` 契约校验失败 | `(device_id, message_id)` 唯一约束去重 |
| POST | `/api/orders` | `telemetry_id`、`fault_level`、`assignee` | `201` 工单；`409` 同遥测已存在工单 | 运维工程师角色 |

固件侧核心函数契约（C11）：`int pa_compute_quota(const capacity_snapshot_t *snap, const queue_item_t *queue, size_t n, quota_result_t *out)` 返回 `0` 成功、`-EINVAL` 参数非法、`-EAGAIN` 快照过期；输出保证 `sum(out[i].quota_kw) <= snap->transformer_limit_kw`。

## 5. 依赖与第三方服务

| 组件 | 版本/约束 | 用途 | 配置键名 | 失败降级 |
| --- | --- | --- | --- | --- |
| Zephyr RTOS | 4.5.0 | 设备端实时内核、Devicetree、MQTT 客户端、看门狗与 ADC 驱动 | `BOARD`、`ZEPHYR_SDK_INSTALL_DIR` | 无板卡时以 `native_sim` 仿真 |
| Eclipse Mosquitto | 2.1.4 | 本地 MQTT 代理 | `MQTT_HOST`、`MQTT_PORT` | 代理不可达时固件本地排队，云端记录离线事件 |
| FastAPI / Uvicorn / Pydantic | 0.168.5 / 0.58.0 / 2.14.4 | REST 接口、参数校验、ASGI 服务 | `APP_HOST`、`APP_PORT` | 配置校验失败时拒绝启动 |
| SQLAlchemy / Alembic / SQLite | 2.1.10 / 1.20.1 / SQLite 3 | ORM、事务、分阶段迁移 | `DATABASE_URL` | 迁移失败时停止启动并保留备份 |
| paho-mqtt | 定稿前核验 | 云端 MQTT 订阅与发布 | `MQTT_USER`、`MQTT_PASSWORD`（仅键名） | 断线重连指数退避 |
| bcrypt | 5.1.0 | 密码哈希 | 无 | 哈希失败返回 500 且不落库 |
| pytest / httpx / ztest | 9.2.0 / 0.29.0 / Zephyr 内置 | 自动化验证 | 无 | 不通过则禁止进入下一 Cxx |

无生成式 AI 模型、无外部付费云服务、无硬件加密模块依赖。

## 6. 横切设计

- **日志**：固件使用 Zephyr `LOG_INF/WRN/ERR` 并带 `device_id` 与 `session_id`；云端使用 Python `logging`，级别由 `LOG_LEVEL` 控制；禁止记录密码、令牌与业主个人信息。
- **异常**：固件所有领域函数返回标准错误码，不直接 `assert` 处理业务异常；云端统一 `HTTPException` 与请求校验错误格式，返回可读中文提示。
- **权限**：三角色 RBAC（物业管理员 / 业主·充电用户 / 运维工程师）在路由依赖层强制检查；业主仅可读自身请求与会话。
- **数据保护**：SQLite 文件每日备份并保留最近 7 份；配置示例仅含键名；MQTT 口令由环境变量注入。
- **并发与幂等**：云端以 `Idempotency-Key` 与 `(device_id, message_id)` 唯一约束防重；固件配额计算在单线程协同上下文内执行，容量快照按版本号生效。
- **时间单位**：所有功率以 kW 保留 2 位小数、电量以 kWh 保留 3 位小数、时间戳统一使用 UTC ISO 8601，界面按 `+08:00` 展示。

## 7. 运行与部署

| 环境 | 固件 | 云端 | 差异 |
| --- | --- | --- | --- |
| 开发 | `west build -b native_sim` + `west test` | `uv run uvicorn backend.main:app --reload --port 8000` | 无真实板卡与电气保护动作 |
| 测试 | `west build -b native_sim` + ztest 注入异常 | `uv run pytest` | 使用独立临时 SQLite 库与本地 Mosquitto |
| 交付 | 按 C01 确认的板卡构建并烧录 | `uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000` | 真机验证保护动作，启用全量功能开关 |

初始化顺序：安装本机 Mosquitto → 云端 `uv sync` 与 `alembic upgrade head` → 启动云端服务 → 固件构建/烧录 → 执行 `scripts/smoke_e2e.sh`。停止方式：先停固件会话并落盘现场，再停云端服务与 Mosquitto，避免遥测丢失。
