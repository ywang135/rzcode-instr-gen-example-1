# 代码开发标准与要求

- 软件名称：衡电社区充电桩有序充电控制软件
- 版本：V1.0
- 文档状态：已确认（方案）；提交计划 `status` 为「草稿」
- 关联文档：[01-software-overview.md](01-software-overview.md)、[02-architecture.md](02-architecture.md)、[04-database-design.md](04-database-design.md)、[06-git-commit-plan.json](06-git-commit-plan.json)、[07-acceptance-cases.md](07-acceptance-cases.md)

## 1. 文件与目录组织

- 固件代码置于 `firmware/`，云端代码置于 `cloud/`，路径前缀与提交计划 `developers.modules` 一致；跨模块契约常量以 `docs/02-architecture.md` 第 4 节为准，不复制业务代码。
- 固件按 `hal/`、`session/`、`queue/`、`power_allocator/`、`protection/`、`telemetry/`、`mqtt_client/` 分目录，头文件放 `include/`，测试放 `tests/`，每个模块不超过 400 行实现代码。
- 云端按 `routers/`、`services/`、`repositories/`、`models/`、`scheduler/`、`queue/`、`ops/` 分目录；静态资源放 `cloud/frontend/`；迁移放 `cloud/migrations/versions/`。
- 统一术语：站点 `site`、充电桩 `charger`、充电请求 `charge_request`、配额决策 `dispatch_decision`、遥测 `telemetry`、运维工单 `maintenance_order`、保护事件 `protection_event`。

## 2. 命名规范

- 固件 C11：文件与目录用小写蛇形 `power_allocator.c`；类型后缀 `_t`（`capacity_snapshot_t`）；函数前缀为模块名 `pa_compute_quota()`；宏全大写 `MAX_CHARGER_COUNT`。
- 云端 Python：模块与函数用小写蛇形，类用大驼峰（`ChargeRequest`），常量全大写；路由函数以动词开头（`create_charge_request`）。
- 前端：HTML 语义化标签，CSS 类名用小写连字符，JS 函数用小写驼峰；不使用全局变量传递业务状态。
- 数据库表名小写蛇形复数，主键 `id`，外键 `<实体>_id`，时间字段 `created_at` / `updated_at`。
- 编号：`Cxx` 提交计划、`AC-xx` 验收用例、`UI-xx` 界面、`Mxx` 迁移，均按已有文件连续编号，不复用或改写已完成编号。

## 3. 注释与文档

- 注释只解释契约、单位、边界与非显而易见的取舍（例如为何紧急标记需审批后才插队），不逐行复述代码。
- 禁止保留 `TODO` 占位实现、无效示例、虚构版本说明或与当前技术栈冲突的旧命令。
- 公开 C 头文件须声明输入约束、返回值错误码与功率单位；云端公开函数须有类型注解与异常说明。
- 技能参考文件不复制进项目目录。

## 4. 日志与异常

- 固件用 Zephyr `LOG_INF/LOG_WRN/LOG_ERR`，每条日志带 `device_id` 与 `session_id`；云端用 `logging.getLogger(__name__)`，级别由 `LOG_LEVEL` 环境变量控制。
- 关键业务事件必须记录：容量快照生效、紧急标记审批、队列重建、配额计算完成、保护动作、遥测去重命中、工单状态变更。
- 不得记录密码、会话令牌、MQTT 口令与业主个人信息；错误日志记录错误码与上下文标识，不记录完整请求体。
- 固件领域函数返回标准错误码（`-EINVAL` 参数非法、`-EAGAIN` 快照过期、`-EPERM` 越权、`-ENOMEM` 缓冲不足），不靠断言处理业务异常；云端统一 `HTTPException` 与 Pydantic 校验错误，返回可读中文提示与标准状态码（`400/401/403/404/409/422/500`）。

## 5. 常量、单位与配置

- 功率统一 kW（2 位小数），电量统一 kWh（3 位小数），时间统一 UTC ISO 8601，界面按 `+08:00` 显示；固件内部功率可用 W 整数计算，输出前转换并记录换算规则。
- 容量上限、保护阈值、排队超时阈值等集中在 `firmware/include/hedian_config.h` 与 `cloud/backend/config.py`，禁止散落魔法数字。
- 配置分层：默认值在代码内 → 本地 `.env`（不提交）→ 环境变量覆盖；提交 `cloud/.env.example` 仅含键名与示例值，不含真实秘密。
- 配置键名：`DATABASE_URL`、`APP_HOST`、`APP_PORT`、`LOG_LEVEL`、`MQTT_HOST`、`MQTT_PORT`、`MQTT_USER`、`MQTT_PASSWORD`、`SESSION_SECRET`、`SEED_ADMIN_PASSWORD`、`SEED_OWNER_PASSWORD`、`SEED_OPS_PASSWORD`、`BOARD`、`ZEPHYR_SDK_INSTALL_DIR`。
- 启动时校验必填配置与数值范围，校验失败立即退出并打印缺项键名，不静默使用不安全的默认值。

## 6. 输入校验、认证授权与幂等

- 所有 HTTP 输入经 Pydantic 模型校验；固件消息经定长解析与范围检查，拒绝超长或负数功率。
- 会话 Cookie 认证（HttpOnly、SameSite=Lax）+ bcrypt 5.1.0 密码哈希；路由依赖层强制角色检查，业主仅可访问自身 `owner_ref` 对应请求。
- 充电请求以 `(site_id, idempotency_key)` 唯一约束防重；遥测以 `(device_id, message_id)` 唯一约束去重；工单以 `telemetry_id` 唯一约束防重复建单。
- 容量快照按 `snapshot_version` 乐观并发；版本冲突返回 409，不覆盖旧快照。
- 数据库写操作在同一事务内提交；固件掉电现场保存采用双缓冲校验，避免半写导致恢复越权。

## 7. 格式化、静态检查与测试

- 固件：`clang-format`（LLVM 风格，4 空格缩进）与 `west build -b native_sim/native/64` 无警告编译。
- 云端：`ruff check cloud/`、`ruff format --check cloud/`、`uv run alembic check`。
- 测试分层：固件 ztest 覆盖队列规则、功率分配、保护状态机与遥测编码；云端 pytest + httpx 覆盖接口、RBAC、迁移、去重与工单流转；交付阶段运行 `scripts/smoke_e2e.sh` 端到端冒烟。
- 每个 Cxx 必须携带对应单元测试与验证命令，核心流程（IN-01~IN-04）不可仅靠手工验证。

## 8. 构建、安装与运行命令

```bash
# 云端依赖与迁移（在 cloud/ 下执行）
cd cloud
uv sync
uv run alembic upgrade head
uv run python -m backend.seed
uv run pytest
uv run uvicorn backend.main:app --reload --port 8000

# 固件构建与测试（在项目根目录，C01 核验 SDK 后执行）
west build -b native_sim/native/64 firmware -d build/native_sim
west build -b native_sim/native/64 firmware/tests -d build/native_sim_tests
bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe

# 断网重放联调（MQTT 代理、迁移、云端服务与落库核对）
bash scripts/replay_smoke.sh

# 代码检查
ruff check cloud/ && ruff format --check cloud/
```

## 9. 功能开关与中间提交可运行性

每个 Cxx 完成后软件必须可编译、可启动、界面不崩溃，不留下半成品入口。未完成能力用默认关闭的功能开关隐藏，功能完整后安排单独提交打开：

| 开关 | 默认（初建阶段） | 打开提交 |
| --- | --- | --- |
| `FEATURE_AUTO_DISPATCH` | `false` | C11（固件）、C12（云端） |
| `FEATURE_PROTECTION` | `false` | C11（固件） |
| `FEATURE_CLOUD_SYNC` | `false` | C11（固件）、C12（云端） |

C11 之后固件侧三项开关默认开启（`HEDIAN_FEATURE_*` 为 `1`），入口不再用条件编译隐藏；开关宏保留用于现场回滚时单独关闭，关闭后仍须通过全链路 ztest 再交付。

C12 之后云端 `FEATURE_AUTO_DISPATCH` 与 `FEATURE_CLOUD_SYNC` 由 `backend/config.py` 的交付态默认值开启，进程启动时读取一次；设置同名环境变量为 `false` 可单独回滚，非法取值直接报配置错误。`/api/features` 对外暴露当前开关，前端同步状态入口据此显示，关闭后仍须跑通 `bash scripts/smoke_e2e.sh` 的云端部分再交付。

## 10. Git 提交说明与协作规范

- 创意阶段选定 `message_style`：`conventional`；主题模板 `{type}({scope}): {description}`，示例 `feat(power): 增加按负荷的动态功率分配`；主题不超过 50 字（最长 72 字符），正文仅在主题无法覆盖必要事实时添加，空一行后用 `* ` 分项。
- 类型使用 `feat`、`fix`、`refactor`、`perf`、`docs`、`test`、`build`、`ci`、`chore`、`revert`；scope 使用简短模块名（`power`、`queue`、`protection`、`telemetry`、`api`、`ui`、`migration` 等）。
- 不使用 Emoji、装饰符号、营销词、AI 署名与 `Co-authored-by`；无外部 PR/Issue 工作流，不写占位编号。
- 合作开发分工：王屹（王屹 / 15590030756@163.com）负责 `firmware/` 固件、算法、ztest 与固件开关；朱思玛（朱思玛 / coolguy2022@sina.com）负责 `cloud/` 云端服务、迁移、Web 界面与 pytest。一个提交主要落在同一人模块内；确需跨模块时由集成负责人提交并在 `changes` 中写明原因。
- 实际提交使用提交当时的真实 Git 身份与时间，不按计划 `planned_at` 改写元数据；提交后把完整 40 位哈希写入 `docs/06-git-commit-plan.json` 对应 `commit_id` 与 `docs/development-progress.md`。
