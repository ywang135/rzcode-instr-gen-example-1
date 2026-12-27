# 数据库模式设计

- 软件名称：衡电社区充电桩有序充电控制软件
- 版本：V1.0
- 文档状态：已确认（方案）；提交计划 `status` 为「草稿」
- 关联文档：[02-architecture.md](02-architecture.md)、[01-software-overview.md](01-software-overview.md)、[06-git-commit-plan.json](06-git-commit-plan.json)、[07-acceptance-cases.md](07-acceptance-cases.md)

## 1. 技术选型

| 项目 | 选型 | 说明 |
| --- | --- | --- |
| 数据库 | SQLite 3 | 单文件、零运维，适合本地/内网部署；开发与测试均使用独立 `.db` 文件 |
| 访问方式 | SQLAlchemy 2.1.10 ORM + 显式事务 | 统一会话工厂，迁移由 Alembic 管理 |
| 迁移工具 | Alembic 1.20.1 | 按功能分阶段 M01~M05，随对应 Cxx 演进，不集中补初始迁移 |
| 开发环境 | `cloud/dev.db` | 每次清空库需重新执行 `alembic upgrade head` |
| 测试环境 | 临时目录 SQLite 文件 | pytest fixture 每次建新库并跑全量迁移 |
| 设备端 | 无数据库 | 固件侧队列与遥测重放使用定长环形缓冲区，掉电现场保存在 Zephyr 设置分区 |

## 2. 实体与字段

### 2.1 `users`（M01，F01/F02/F08）

| 字段 | 类型 | 必填 | 默认值 | 约束 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | INTEGER | 是 | 自增 | 主键 | 用户编号 |
| `username` | VARCHAR(32) | 是 | 无 | 唯一、非空 | 登录名 |
| `password_hash` | VARCHAR(128) | 是 | 无 | 非空 | bcrypt 哈希，不存明文 |
| `role` | VARCHAR(24) | 是 | 无 | CHECK in (`property_admin`,`owner`,`ops_engineer`) | 三角色 RBAC |
| `owner_ref` | VARCHAR(40) | 否 | NULL | 唯一（非空时） | 业主脱敏标识，仅 `owner` 角色使用 |
| `created_at` | DATETIME | 是 | 当前 UTC | 非空 | 数据库默认值 |
| `updated_at` | DATETIME | 是 | 当前 UTC | 非空 | 应用层更新 |

### 2.2 `sites` 与 `chargers`（M02，F01）

| 表 | 字段 | 类型 | 必填 | 默认值 | 约束 |
| --- | --- | --- | --- | --- | --- |
| `sites` | `id` | INTEGER | 是 | 自增 | 主键 |
| `sites` | `code` | VARCHAR(24) | 是 | 无 | 唯一、正则 `^[A-Z0-9-]{3,24}$` |
| `sites` | `transformer_limit_kw` | NUMERIC(8,2) | 是 | 无 | CHECK 30~2000 |
| `sites` | `snapshot_version` | INTEGER | 是 | 1 | 乐观并发版本号 |
| `sites` | `updated_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 |
| `chargers` | `id` | INTEGER | 是 | 自增 | 主键 |
| `chargers` | `site_id` | INTEGER | 是 | 无 | 外键 `sites.id` ON DELETE RESTRICT |
| `chargers` | `code` | VARCHAR(24) | 是 | 无 | 站点内唯一 |
| `chargers` | `rated_kw` | NUMERIC(6,2) | 是 | 无 | CHECK 3.5~60 且不超过站点容量上限（应用层校验） |
| `chargers` | `stage_constraint` | VARCHAR(32) | 是 | `cc_cv` | 充电阶段约束枚举 |
| `chargers` | `status` | VARCHAR(20) | 是 | `idle` | CHECK in (`idle`,`queued`,`charging`,`protected`,`locked`) |

### 2.3 `charge_requests` 与 `dispatch_decisions`（M03，F02/F04/F05）

| 表 | 字段 | 类型 | 必填 | 默认值 | 约束 |
| --- | --- | --- | --- | --- | --- |
| `charge_requests` | `id` | INTEGER | 是 | 自增 | 主键 |
| `charge_requests` | `request_no` | VARCHAR(36) | 是 | 无 | 唯一 |
| `charge_requests` | `site_id` | INTEGER | 是 | 无 | 外键 `sites.id` |
| `charge_requests` | `owner_ref` | VARCHAR(40) | 是 | 无 | 非空 |
| `charge_requests` | `charger_id` | INTEGER | 是 | 无 | 外键 `chargers.id` |
| `charge_requests` | `target_kwh` | NUMERIC(8,3) | 是 | 无 | CHECK 5~100 |
| `charge_requests` | `urgent` | BOOLEAN | 是 | 0 | 紧急标记 |
| `charge_requests` | `urgent_approved` | BOOLEAN | 是 | 0 | 物业审批通过后才参与插队 |
| `charge_requests` | `queue_position` | INTEGER | 是 | 无 | 重建队列时更新 |
| `charge_requests` | `status` | VARCHAR(20) | 是 | `queued` | CHECK in (`queued`,`approved`,`charging`,`completed`,`cancelled`) |
| `charge_requests` | `idempotency_key` | VARCHAR(64) | 是 | 无 | 与 `site_id` 组成唯一索引 |
| `charge_requests` | `created_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 |
| `dispatch_decisions` | `id` | INTEGER | 是 | 自增 | 主键 |
| `dispatch_decisions` | `site_id` | INTEGER | 是 | 无 | 外键 `sites.id` |
| `dispatch_decisions` | `snapshot_version` | INTEGER | 是 | 无 | 非空 |
| `dispatch_decisions` | `request_id` | INTEGER | 是 | 无 | 外键 `charge_requests.id` |
| `dispatch_decisions` | `quota_kw` | NUMERIC(6,2) | 是 | 无 | CHECK >= 0 |
| `dispatch_decisions` | `score` | NUMERIC(8,4) | 是 | 无 | 加权得分 |
| `dispatch_decisions` | `reason_json` | TEXT | 是 | 无 | 过滤顺序、得分因子与淘汰理由明细 |
| `dispatch_decisions` | `created_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 |

### 2.4 `telemetry_messages`、`sync_dedup` 与 `maintenance_orders`（M04，F07）

| 表 | 字段 | 类型 | 必填 | 默认值 | 约束 |
| --- | --- | --- | --- | --- | --- |
| `telemetry_messages` | `id` | INTEGER | 是 | 自增 | 主键 |
| `telemetry_messages` | `device_id` | VARCHAR(32) | 是 | 无 | 非空 |
| `telemetry_messages` | `message_id` | VARCHAR(64) | 是 | 无 | 与 `device_id` 组成唯一索引（幂等核心） |
| `telemetry_messages` | `firmware_version` | VARCHAR(32) | 是 | 无 | 非空 |
| `telemetry_messages` | `sequence` | INTEGER | 是 | 无 | 非空 |
| `telemetry_messages` | `site_id` | INTEGER | 是 | 无 | 外键 `sites.id` |
| `telemetry_messages` | `session_id` | VARCHAR(36) | 否 | NULL | 关联充电会话 |
| `telemetry_messages` | `total_power_kw` | NUMERIC(8,2) | 是 | 无 | CHECK >= 0 |
| `telemetry_messages` | `protection_events_json` | TEXT | 是 | `[]` | 保护事件数组 |
| `telemetry_messages` | `received_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 |
| `sync_dedup` | `id` | INTEGER | 是 | 自增 | 主键 |
| `sync_dedup` | `device_id` | VARCHAR(32) | 是 | 无 | 与 `message_id` 组成唯一索引 |
| `sync_dedup` | `message_id` | VARCHAR(64) | 是 | 无 | 非空 |
| `sync_dedup` | `first_received_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 |
| `sync_dedup` | `duplicate_count` | INTEGER | 是 | 0 | 每次重复上报加 1 |
| `maintenance_orders` | `id` | INTEGER | 是 | 自增 | 主键 |
| `maintenance_orders` | `order_no` | VARCHAR(36) | 是 | 无 | 唯一 |
| `maintenance_orders` | `telemetry_id` | INTEGER | 是 | 无 | 外键 `telemetry_messages.id`，唯一（防重复建单） |
| `maintenance_orders` | `fault_level` | VARCHAR(12) | 是 | 无 | CHECK in (`low`,`medium`,`high`) |
| `maintenance_orders` | `status` | VARCHAR(16) | 是 | `pending` | CHECK in (`pending`,`processing`,`completed`) |
| `maintenance_orders` | `resolution` | VARCHAR(500) | 否 | NULL | 处理结论 |
| `maintenance_orders` | `assignee` | VARCHAR(32) | 是 | 无 | 运维工程师用户名 |
| `maintenance_orders` | `created_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 |

### 2.5 `audit_logs`（M05，F08）

| 字段 | 类型 | 必填 | 默认值 | 约束 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `id` | INTEGER | 是 | 自增 | 主键 | 记录编号 |
| `actor` | VARCHAR(32) | 是 | 无 | 非空 | 操作人用户名 |
| `action` | VARCHAR(48) | 是 | 无 | 非空 | 动作枚举，如 `capacity.update`、`request.urgent_approve`、`order.close` |
| `target_type` | VARCHAR(32) | 是 | 无 | 非空 | 目标实体名 |
| `target_id` | VARCHAR(36) | 是 | 无 | 非空 | 目标编号 |
| `detail_json` | TEXT | 否 | NULL | 合法 JSON | 变更前后摘要，不含秘密 |
| `created_at` | DATETIME | 是 | 当前 UTC | 数据库默认值 | 记录时间 |

## 3. 关系与生命周期

- `sites` 1:N `chargers`、`charge_requests`、`telemetry_messages`；删除站点时若存在关联记录，外键 `ON DELETE RESTRICT` 阻止物理删除，需要先归档。
- `charge_requests` 1:N `dispatch_decisions`；每次容量快照变化或队列重排生成新决策记录，历史不覆盖，以便核对分派理由。
- `telemetry_messages` 1:1 `maintenance_orders`（按 `telemetry_id` 唯一）；`sync_dedup` 独立记录重复次数，不重复写入遥测主表。
- 所有表保留 `created_at`；`users` 与 `sites` 保留 `updated_at`。业务记录不物理删除，请求取消与工单关闭均通过状态字段表达。
- 遥测与审计记录保留 180 天，超期由运维脚本归档到 SQLite 备份文件后清理，不在业务代码中自动删除。

## 4. 索引与查询

| 索引 | 表与列 | 类型 | 理由 |
| --- | --- | --- | --- |
| `ix_chargers_site_id` | `chargers(site_id)` | 普通 | 按站点查询桩群列表 |
| `uq_chargers_site_code` | `chargers(site_id, code)` | 唯一 | 桩编号站点内唯一 |
| `ix_requests_site_status_pos` | `charge_requests(site_id, status, queue_position)` | 组合 | 排队看板按站点与状态顺序读取 |
| `uq_requests_site_idem` | `charge_requests(site_id, idempotency_key)` | 唯一 | 防重复提交充电请求 |
| `ix_decisions_site_time` | `dispatch_decisions(site_id, created_at)` | 组合 | 按时间窗检索配额决策理由 |
| `uq_telemetry_device_message` | `telemetry_messages(device_id, message_id)` | 唯一 | 遥测幂等去重核心约束 |
| `ix_telemetry_site_received` | `telemetry_messages(site_id, received_at)` | 组合 | 监控台按时间与站点筛选遥测 |
| `uq_orders_telemetry` | `maintenance_orders(telemetry_id)` | 唯一 | 同一遥测只生成一条工单 |
| `ix_audit_created_at` | `audit_logs(created_at)` | 普通 | 审计记录按时间倒序分页 |

## 5. 迁移计划

| 编号 | 关联提交 | 内容 | 升级与回滚 | 验证 |
| --- | --- | --- | --- | --- |
| M01 | C02 | 创建 `users` 表与角色 CHECK 约束 | 升级 `alembic upgrade head`；回滚 `alembic downgrade -1` 删表 | pytest 校验唯一用户名与角色约束 |
| M02 | C03 | 创建 `sites`、`chargers` 表与组合唯一索引 | 按依赖顺序建表；回滚先删 `chargers` 再删 `sites` | 校验桩编号站点内唯一与容量范围 |
| M03 | C06 | 创建 `charge_requests`、`dispatch_decisions` 与索引 | 建表并回填空表；回滚按外键逆序 | 校验请求幂等键与决策理由 JSON 可解析 |
| M04 | C08 | 创建 `telemetry_messages`、`sync_dedup`、`maintenance_orders` | 建表并建唯一约束；回滚按外键逆序 | 重复消息 ID 插入触发唯一约束且不产生重复工单 |
| M05 | C10 | 创建 `audit_logs` 表与时间索引 | 建表；回滚删表 | 校验审计记录写入与按时间查询 |

## 6. 数据初始化与测试

- 必要种子数据：通过 `uv run python -m backend.seed` 初始化 1 名物业管理员、1 名业主、1 名运维工程师、1 个站点与 4 台充电桩；密码由部署时环境变量提供，示例文件不含真实口令。
- 模型与迁移一致性检查：`uv run alembic check`；干净库初始化：删除临时 `.db` 后执行 `alembic upgrade head` 并运行种子脚本；升级验证：从 M01 依次升级到 M05，每步执行对应 AC。
- 测试数据使用独立临时库，不污染 `cloud/dev.db`。

## 7. 安全与备份

- `users.password_hash` 仅存 bcrypt 哈希；`owner_ref` 存脱敏标识，不存手机号或身份证号；审计 `detail_json` 不含密码、令牌与个人信息。
- 数据库文件权限限制为当前用户可读写；每日备份 `cloud/backups/dev-YYYYMMDD.db` 并保留最近 7 份；恢复时先停云端服务，核对备份完整性后再替换。
