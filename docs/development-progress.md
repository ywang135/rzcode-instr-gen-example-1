# 开发进度

- 软件名称：衡电社区充电桩有序充电控制软件
- 版本：V1.0
- 项目根目录：`/Users/sima/WorkBuddy/2026-12-27-10-47-03/衡电社区充电桩有序充电控制软件`
- 计划版本：草稿（`docs/06-git-commit-plan.json`，`message_style: conventional`）
- 初始化时间：2026-12-27T13:45:13+08:00
- 总体状态：已完成（C01~C12 全部完成；完整交付冒烟 8 项 PASS 全部通过，合作开发者身份按提交计划切换）
- 下一目标：无（C01~C12 已完成，可进入质检阶段）

本文件只记录已实际执行并留下证据的结果。后续以代码、测试结果和 Git 提交哈希为证据，不手工把计划改成完成；`commit_id` 仅填写真实 40 位小写哈希。

## 合作开发者

| 姓名 | 邮箱 | 负责模块 |
| --- | --- | --- |
| 王屹 | 15590030756@163.com | `firmware/` 设备端 Zephyr 固件、算法、ztest 与固件开关 |
| 朱思玛 | coolguy2022@sina.com | `cloud/` 云端服务、迁移、Web 界面与 pytest |

## 目标进度表

| 编号 | 目标 | 状态 | 依赖 | 验收用例 | 实际提交哈希 | 证据 |
| --- | --- | --- | --- | --- | --- | --- |
| C01 | 建立 Zephyr 固件骨架与 native_sim 仿真 | 已完成 | 无 | AC-01 | 0429e018fe233adea8cdcd54599b1b71297d4bdf | `west build --pristine -b native_sim/native/64 firmware -d build/native_sim` 退出码 0；`west build -b native_sim/native/64 firmware/tests -d build/native_sim_tests` 退出码 0；`./build/native_sim_tests/zephyr/zephyr.exe` 输出 `SUITE PASS - 100.00% [session_sm]` 与 `PROJECT EXECUTION SUCCESSFUL`；固件启动日志输出 `固件启动完成,会话=INIT-SESSION,状态=0` |
| C02 | 建立云端骨架、登录与 M01 迁移 | 已完成 | C01 | AC-02 | 28af62f95de72dc39b615c600d4622a31981f627 | `uv sync` 通过；`uv run alembic upgrade head` 执行 M01；`uv run alembic check` 无新增变更；`uv run pytest tests/test_auth.py -q` 5 passed；`uv run ruff check .` 与 `uv run ruff format --check .` 通过；真实启动 uvicorn：`GET /health` 200 `{"status":"ok"}`、`POST /api/auth/login` 200 且返回 HttpOnly/SameSite=lax 会话 Cookie、`GET /api/auth/me` 200、错误口令 401 `{"detail":"用户名或密码错误"}`、`GET /` 200 提供 UI-01 |
| C03 | 实现桩群与容量配置 | 已完成 | C02 | AC-03 | 4883ba91b6b731d3d24944bff3a92f379bd9f82e | `uv run alembic upgrade head` 执行 M02；`uv run alembic check` 无新增变更；`uv run pytest -q` 11 passed；`uv run ruff check .` 与 `uv run ruff format --check .` 通过；真实启动 uvicorn：GET `/api/sites/SITE-A/capacity` 200 返回 4 台桩与 `remaining_kw=120.00`；合法更新 200 且 `snapshot_version` 1→2；`transformer_limit_kw=10` 与 `rated_kw=200` 均 422；旧版本 409「快照版本已变更，请刷新后重试」；业主提交 403；GET `/capacity.html` 200 |
| C04 | 实现会话状态机与公平队列 | 已完成 | C01 | AC-04 | d89d15c539b40b2122146a96f44b5f8543564753 | `bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests` 与固件构建退出码 0；`bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe` 输出 `SUITE PASS - 100.00% [hedian_queue]: pass = 3, fail = 0`、`SUITE PASS - 100.00% [session_sm]: pass = 2, fail = 0`、`PROJECT EXECUTION SUCCESSFUL`；固件启动日志 `固件启动完成,会话=INIT-SESSION,状态=0(待机),队列=0`；`FEATURE_CLOUD_SYNC=0` 默认关闭云端同步入口 |
| C05 | 实现动态功率分配与理由输出 | 已完成 | C04 | AC-05 | beea3cf128b2657aa5a60af138534381394f1e96 | `bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests` 与固件构建退出码 0；`bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe` 输出 `[hedian_queue] pass=3`、`[power_allocator] pass=4`、`[session_sm] pass=2`、`PROJECT EXECUTION SUCCESSFUL`；相同输入逐字段一致，30.00kW 与 15.00kW 两档均不越限，恒压桩按70%降额且零配额带淘汰理由；`FEATURE_AUTO_DISPATCH=0` 默认关闭自动分配入口 |
| C06 | 实现云端请求受理与决策留痕 | 已完成 | C03 | AC-06 | dcc47a0de28d8700028de45982e46921ff039f96 | `uv run alembic upgrade head` 执行 M03；`uv run alembic check` 无新增变更；`uv run pytest -q` 16 passed；`uv run ruff check .` 与 `uv run ruff format --check .` 通过；真实启动 uvicorn：首次提交 `201` 返回 `REQ-*` 与排队序号 1，同幂等键重复提交 `200` 且编号一致；未审批紧急标记不插队，物业审批后 `urgent_approved=true`、`queue_position=1` 且 `dispatch_decisions` 追加 `urgent_approve` 理由 JSON、`snapshot_version=1`；`GET /requests.html` 200；`FEATURE_AUTO_DISPATCH=false` 默认关闭自动配额下发 |
| C07 | 实现分级保护与掉电续充 | 已完成 | C05 | AC-07、AC-08 | f38ea63d654a53b3d2c0ff02e713f1370a4347a3 | `bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests` 与固件构建退出码 0；`bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe` 输出 `[hedian_queue] pass=3`、`[power_allocator] pass=4`、`[protection] pass=5`、`[session_sm] pass=2`、`PROJECT EXECUTION SUCCESSFUL`；1.15倍过流降额不停机、1.05倍过温与接地停机锁定、双缓冲掉电现场CRC校验与安全续充、损坏现场拒绝续充并安全停机、非法电量与空标识返回-EINVAL；`FEATURE_PROTECTION=0` 默认关闭保护联动入口 |
| C08 | 实现遥测契约、幂等去重与工单记录 | 已完成 | C06 | AC-09 | f34e60c3df27534e0e4c3c5a2cf15c3d717f803b | `uv run alembic upgrade head` 执行 M04；`uv run alembic check` 无新增变更；`uv run pytest -q` 21 passed；`uv run ruff check .` 与 `uv run ruff format --check .` 通过；真实启动 uvicorn：首次 `POST /api/telemetry` 200 返回 `status=accepted` 与 `order_no=WO-*`，重复提交 200 返回 `status=duplicate`、`duplicate_count=1`；`GET /api/orders` 200 且工单可反查 `firmware_version=0.1.0`、`fault_level=high`；重复建单 409；`GET /api/telemetry/dedup` 200；`GET /telemetry.html` 与 `/orders.html` 200；`GET /api/features` 返回 `auto_dispatch=false`、`cloud_sync=false` |
| C09 | 实现固件 MQTT 遥测与断网重放 | 已完成 | C07、C08 | AC-10 | 295fec21f9241c7b0c92f10deaa3402067da5dc8 | `bash scripts/hedian_west.sh build -b native_sim/native/64 firmware/tests -d build/native_sim_tests` 与固件构建退出码 0；`bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe` 输出 `[hedian_mqtt] pass=3`、`[hedian_telemetry] pass=3`、`[hedian_queue] pass=3`、`[power_allocator] pass=4`、`[protection] pass=5`、`[session_sm] pass=2`、`PROJECT EXECUTION SUCCESSFUL`；编码JSON与云端契约逐字一致、主题 `hedian/v1/telemetry/SITE-A/A-01`，重复帧返回-EEXIST、非递增序列号返回-EINVAL、队列满返回-ENOMEM，重连后按sequence重放并清空队列；`bash scripts/replay_smoke.sh` 以 Mosquitto 2.1.4 容器发布4次（含1次重复）→ 受理状态 `['accepted','accepted','duplicate','accepted']` → 干净库仅3条遥测、`sync_dedup` 计数1、高等级工单1条；`FEATURE_CLOUD_SYNC=0` 默认关闭同步入口 |
| C10 | 实现运维监控台与审计记录 | 已完成 | C08 | AC-11 | 6fcc9910b67313cf9ce4b592d237a40fd458f506 | `uv run alembic upgrade head` 执行 M05；`uv run alembic check` 无新增变更；`uv run pytest -q` 24 passed；`uv run ruff check .` 与 `uv run ruff format --check .` 通过；真实启动 uvicorn：容量变更 200、请求创建 201、遥测 200；工单 `pending→completed` 越级返回 409 且状态不变，合法顺序 `pending→processing→completed` 均 200；`GET /api/audit` 200 返回 `capacity.update`(admin) 与 2 条 `order.status_change`(ops)；`GET /orders.html` 200 含审计视图，`/telemetry.html` 含去重提示 |
| C11 | 开启固件侧功能开关 | 已完成 | C09、C10 | AC-12 | 8fe1e116a73daacbb78709b3437590c7d9c4a61a | `bash scripts/hedian_west.sh build -b native_sim/native/64 firmware -d build/native_sim` 与测试构建退出码 0；`bash scripts/hedian_west.sh run ./build/native_sim_tests/zephyr/zephyr.exe` 新增 `[hedian_full_chain] pass=1`，连同 `[hedian_mqtt] pass=3`、`[hedian_telemetry] pass=3`、`[hedian_queue] pass=3`、`[power_allocator] pass=4`、`[protection] pass=5`、`[session_sm] pass=2` 共 21 项通过、`PROJECT EXECUTION SUCCESSFUL`；固件启动日志 `开关=auto:1,protect:1,sync:1`，入口不再条件编译隐藏 |
| C12 | 开启云端开关并完成交付冒烟 | 已完成 | C11 | AC-12 | 96c8687f7516adaa2ed0b97242dbe83da521b905 | `uv run alembic upgrade head` 与 `uv run alembic check` 通过（No new upgrade operations detected）；`uv run pytest -q` 24 passed；`uv run ruff check .` 与 `uv run ruff format --check .` 通过；`bash scripts/smoke_e2e.sh` 输出 8 项全部通过：固件构建与 ztest 出现 `PROJECT EXECUTION SUCCESSFUL`，云端迁移与静态检查通过，服务就绪，交付开关与 UI-01~UI-06 入口可用，容量 60.00 kW 与 3 台可用桩生效，2 条请求排队且 `reason_json.auto_dispatch=true`，遥测首次受理与重复上报去重、高等级工单顺序流转与审计留痕，落库行数与 60.00 kW 容量约束一致；`GET /api/features` 返回 `auto_dispatch=true`、`cloud_sync=true`；`bash scripts/replay_smoke.sh` 回归通过（4 次上报仅落 3 条遥测、去重计数 1、工单 1 条）；实际改动 9 文件 275 增 12 删，超出预估 6 文件/220 行，因新增 236 行冒烟脚本及同步 AC-12 与指导文件，仍低于单次 20 文件/1000 行上限 |

## 环境记录（2026-12-27）

- Zephyr 4.5.0 与 west 1.5.0、ninja 1.13.2、jsonschema 4.26.0、pyelftools 0.33 已就绪；Zephyr 工作区由 `west init -l firmware` 与 `west update` 初始化。
- Zephyr 的 POSIX 架构仅支持 Linux；macOS 上通过 `scripts/hedian_west.sh` 在 `hedian-zephyr-build:local` 容器中执行相同 `west` 命令，使用 `-b native_sim/native/64` 与 `ZEPHYR_TOOLCHAIN_VARIANT=host`。Zephyr 4.5.0 无 `west test` 子命令，ztest 改为构建 `firmware/tests` 并运行 `zephyr.exe`。
- 指导文件与计划中的验证命令已同步为上述实际可执行形式；Mosquitto 尚未安装，留待联调阶段处理。

## 验收结果记录位置

- AC-01、AC-04、AC-05、AC-07、AC-08、AC-10 的固件侧结果：ztest 输出日志与 `firmware/tests/` 用例清单。
- AC-02、AC-03、AC-06、AC-09、AC-11 的云端结果：pytest 输出日志、`cloud/migrations/versions/` 迁移记录与 UI 截图。
- AC-10、AC-12 的端到端结果：`scripts/replay_smoke.sh` 与 `scripts/smoke_e2e.sh` 执行输出（AC-12 已由 `smoke_e2e.sh` 的 8 项 PASS 汇总与 `docs/development-progress.md` C12 证据覆盖），质检阶段并入 `docs/quality-report.md`。

## 中断与恢复

中断后先执行 `python3 <技能目录>/scripts/project_status.py <项目根目录> --format markdown` 与 `git status`，核对已完成提交的真实哈希并回填上表，再从「下一目标」继续；若实际实现与计划不一致，先更新 `docs/06-git-commit-plan.json` 与 `docs/07-acceptance-cases.md`，不改写已有提交历史。

C12 是计划中最后一个目标，其真实哈希只能在提交生成之后回填，因此 `docs/06-git-commit-plan.json` 与 `docs/development-progress.md` 的 C12 证据回填保留为工作区未提交改动；质检阶段按「计划外和未提交改动已说明」记录，不改写已有提交历史。
