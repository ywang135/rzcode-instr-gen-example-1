# 衡电社区充电桩有序充电控制软件 V1.0 开发指导

## 1. 项目简介与阅读顺序

本软件面向社区配电容量受限场景，由 Zephyr RTOS 4.5.0 充电桩控制固件与 FastAPI 云端运维后台组成，实现动态功率分配、公平排队、分级保护与遥测去重。V1.0 不含计量计费与支付。

指导文件清单与建议阅读顺序：

1. [docs/01-software-overview.md](docs/01-software-overview.md)：定位、四层独创性说明、功能范围与技术路线
2. [docs/02-architecture.md](docs/02-architecture.md)：软硬件架构、目录、接口契约与部署
3. [docs/03-ui-design.md](docs/03-ui-design.md)：UI-01~UI-06 界面、状态与跳转
4. [docs/04-database-design.md](docs/04-database-design.md)：SQLite 实体、索引与 M01~M05 迁移
5. [docs/05-development-standards.md](docs/05-development-standards.md)：命名、配置、异常、测试、构建与提交规范
6. [docs/06-git-commit-plan.json](docs/06-git-commit-plan.json)：C01~C12 提交计划（`status: 草稿`）
7. [docs/07-acceptance-cases.md](docs/07-acceptance-cases.md)：AC-01~AC-12 验收用例
8. [docs/development-progress.md](docs/development-progress.md)：真实进度与证据记录

## 2. 环境要求

| 项目 | 要求 | 本机状态（2026-12-27 只读检测） |
| --- | --- | --- |
| 操作系统 | macOS 或 Linux（arm64/x86_64） | macOS arm64 |
| Python | 3.13.12，uv 0.12.19 | 已安装 |
| 固件工具链 | Zephyr RTOS 4.5.0、west、ninja、Zephyr SDK、cmake、clang | cmake 4.3.2 与 clang 21 已安装；west、ninja、SDK 未安装 |
| 消息代理 | Eclipse Mosquitto 2.1.4 | 由 `eclipse-mosquitto:2` 容器提供 2.1.4，联调时启动 |
| 云端依赖 | FastAPI 0.168.5、SQLAlchemy 2.1.10、Alembic 1.20.1 等 | 由 `uv sync` 在 `cloud/.venv` 安装 |
| 硬件 | 开发阶段 `native_sim` 仿真；交付阶段支持 Zephyr 的板卡与电气测试环境 | 板卡型号于 C01 确认 |

## 3. 安装与初始化

```bash
# 1. 云端依赖与数据库迁移（在 cloud/ 下）
cd cloud
uv sync
cp .env.example .env          # 按部署环境填写，不提交 .env
# 必须设置 SESSION_SECRET（>=16字符）与三个 SEED_*_PASSWORD 后执行迁移与种子脚本
uv run alembic upgrade head
uv run python -m backend.seed

# 2. 本地 MQTT 代理与断网重放联调（Docker 提供 Mosquitto 2.1.4）
bash scripts/replay_smoke.sh

# 3. 固件构建与仿真测试（在项目根目录，C01 完成 SDK 与板卡核验后）
# Linux主机直接执行west；macOS上native_sim仅支持Linux，用封装脚本调用同一west命令
bash scripts/hedian_west.sh build -b native_sim/native/64 firmware -d build/native_sim
bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests
bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe

# 4. 交付冒烟（临时库与临时端口，脚本自动清理）
bash scripts/smoke_e2e.sh
```

在 Linux 主机上等价命令为 `west build -b native_sim/native/64 firmware -d build/native_sim`（需 `ZEPHYR_TOOLCHAIN_VARIANT=host`），ztest 通过构建 `firmware/tests` 并运行 `build/native_sim_tests/zephyr/zephyr.exe` 执行；Zephyr 4.5.0 不提供 `west test` 子命令。`scripts/hedian_west.sh` 挂载项目目录到 Linux 容器并复用宿主机代理，首次执行会构建 `hedian-zephyr-build:local` 镜像，包含 cmake、ninja、gcc、dtc、west 及 Python 依赖；构建产物仍写入项目内 `build/`。

`scripts/replay_smoke.sh` 启动 `eclipse-mosquitto:2` 容器（2.1.4），以订阅/发布方式模拟断网重放的 4 次上报（含 1 次重复），把收到的 JSON 转发到云端 `/api/telemetry`，并核对干净库中只落 3 条遥测、去重计数 1、工单 1 条。脚本自动清理容器与临时数据库，端口使用 1883 与 18010。

`scripts/smoke_e2e.sh` 是最终交付冒烟入口，依次执行固件构建与全链路 ztest、M01~M05 迁移、`ruff`/`pytest`、种子数据与服务启动，再走「容量配置 → 请求排队与自动分配留痕 → 遥测受理与去重 → 保护事件工单流转 → 审计记录」，最后直接查库核对行数与 60.00 kW 容量约束，输出各步骤 PASS 汇总。脚本使用临时 SQLite 库与 18011 端口（可用 `SMOKE_APP_PORT` 调整），退出时自动清理；没有 Docker 环境时用 `SKIP_FIRMWARE=1 bash scripts/smoke_e2e.sh` 只跑云端部分。验收结果记录到 `docs/development-progress.md` 的「验收结果记录位置」，质检阶段另见 `docs/quality-report.md`。

## 4. 向 Code Agent 提供项目

把整个项目目录提供给 Code Agent，并要求其先阅读 `INSTRUCTIONS.md` 与 `docs/` 下全部指导文件，再检查 Git 状态与现有代码，按 `docs/06-git-commit-plan.json` 的 `Cxx` 顺序推进。每个目标完成后运行对应 `verification` 命令，并把真实提交哈希回填到计划与进度文件。

调用示例（路径替换为实际项目根目录）：

```text
/rzcode-instr-gen 创意 「衡电社区充电桩有序充电控制软件」
/rzcode-instr-gen 开发 「/Users/sima/WorkBuddy/2026-12-27-10-47-03/衡电社区充电桩有序充电控制软件」
/rzcode-instr-gen 继续开发 「/Users/sima/WorkBuddy/2026-12-27-10-47-03/衡电社区充电桩有序充电控制软件」
/rzcode-instr-gen 进度 「/Users/sima/WorkBuddy/2026-12-27-10-47-03/衡电社区充电桩有序充电控制软件」
/rzcode-instr-gen 检查 「/Users/sima/WorkBuddy/2026-12-27-10-47-03/衡电社区充电桩有序充电控制软件」
```

## 5. 开发循环

1. 从 `docs/development-progress.md` 的「下一目标」确认当前 `Cxx`，核对其 `depends_on`、目录、作者与 `AC-xx`。
2. 阅读 `guidance` 指明的指导章节，按 `changes` 实现并可同步补充对应测试与迁移。
3. 执行 `verification` 中的全部命令，确认 `AC-xx` 的预期结果可观察。
4. 按 `conventional` 方案编写提交说明，使用提交当时的真实 Git 身份与时间提交，不按 `planned_at` 改写元数据。
5. 把完整 40 位提交哈希写入 `docs/06-git-commit-plan.json` 对应 `commit_id`，并在 `docs/development-progress.md` 记录状态、哈希与证据。
6. 交付态 `FEATURE_AUTO_DISPATCH`、`FEATURE_CLOUD_SYNC` 与固件侧 `HEDIAN_FEATURE_*` 默认开启；现场回滚可单独设置 `FEATURE_AUTO_DISPATCH=false`、`FEATURE_CLOUD_SYNC=false` 或关闭对应固件宏，关闭后仍须通过全链路 ztest 再交付。

中断恢复：先运行 `python3 <技能目录>/scripts/project_status.py <项目根目录> --format markdown` 与 `git status`，核对真实提交与未提交改动，再从下一目标继续。代码与方案不一致时，先修订指导文件与验收用例，再继续实现，不改写已有 Git 历史。

## 6. 质检与最终交付

C11、C12 完成后执行全量检查：

```bash
bash scripts/hedian_west.sh build --pristine -b native_sim/native/64 firmware -d build/native_sim
bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests
bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe
cd cloud && uv run alembic upgrade head && uv run alembic check && uv run pytest && uv run ruff check . && uv run ruff format --check .
cd .. && bash scripts/smoke_e2e.sh
```

质检阶段由 `/rzcode-instr-gen 检查` 生成 `docs/quality-report.md`，记录检查证据、问题及修复建议；通过后可使用软宝宝生成源代码文档并做 AIGC 检查。

最终交付的验收结果按链路记录：固件侧 ztest 输出日志与 `firmware/tests/` 用例清单、云端 pytest 输出日志与 `cloud/migrations/versions/` 迁移记录、端到端 `bash scripts/replay_smoke.sh` 与 `bash scripts/smoke_e2e.sh` 执行输出，汇总写入 `docs/development-progress.md` 的「验收结果记录位置」与各目标「证据」列，质检阶段再并入 `docs/quality-report.md`。本指导文件只提供材料辅助，不承诺软著登记结果。

## 7. 常见问题

- **west 或 Zephyr SDK 缺失**：C01 前按官方文档安装对应版本；仅验证算法时先用 `west build -b native_sim` 的主机仿真目标，不改动全局 Python 环境。
- **uv 依赖安装失败**：核对 Python 3.13.12 与 `uv.lock`，执行 `uv sync --locked`；不混用 pip 全局包。
- **Alembic 迁移失败**：检查 `DATABASE_URL` 指向的库文件与当前版本 `uv run alembic current`，从 `cloud/backups/` 恢复后重试；不要删除已有迁移文件重写历史。
- **端口 8000 冲突**：使用 `--port` 指定其他端口并同步更新前端 API 基址；或先停止占用进程。
- **Mosquitto 不可用**：固件进入本地队列缓存，云端显示离线提示；恢复代理后按 sequence 重放，重复消息由 `(device_id, message_id)` 唯一约束去重。
- **工作区有未提交改动**：先识别文件归属与对应 `Cxx`，属于当前目标的随目标提交，不属于的保留，不清理看似无关的文件。
