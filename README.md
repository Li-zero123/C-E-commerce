# Crossr 跨境电商 Agent 平台

## Day 10 工作台

先完成下方的依赖安装、Day 7 数据库迁移与样例初始化。确认 PostgreSQL 在线，在项目根目录运行：

```powershell
.venv/Scripts/python.exe scripts/dev.py
```

打开 [工作台](http://127.0.0.1:8502)。脚本在本机启动 8001 API、独立 worker 和 8502 前端，共享仅本次启动有效的开发令牌。Ctrl+C 停止。不要同时运行 Day 9 单独启动命令。此模式仅适合单用户本机开发，所有访问者共用样例计划员身份。

在智能供应链提交有效在途 15 或 0，打开任务与复核检查结果。其他四页是独立试算。见 [第二周验收报告](docs/11_第二周验收报告.md)。

## Windows 本机运行

在项目根目录执行。需 Python 3.12 或 3.13；已安装 uv 时可将下方 .tools/bin/uv.exe 替换为 uv，跳过第一行。

```powershell
python -m pip install --target .tools uv==0.14.0
.tools/bin/uv.exe sync --locked
.venv/Scripts/python.exe -m pytest -q
```

分别在两个 PowerShell 窗口执行以下两行，停止时各按 Ctrl+C：

```powershell
.venv/Scripts/python.exe -m uvicorn ecom_agent.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
.venv/Scripts/python.exe -m streamlit run apps/web/app.py --server.address=127.0.0.1 --server.port=8501 --server.headless=true
```

单独启动方式可访问 [前端](http://127.0.0.1:8501)、[API 文档](http://127.0.0.1:8000/docs) 和 [健康检查](http://127.0.0.1:8000/health/live)。未配置开发身份和后台进程时不支持任务联调。

默认无需 .env。需要调整地址或日志级别时参考 .env.example 创建本地 .env。CROSSR_API_URL 指向后端根地址。仅接受 offline 模式，无需 ERP 凭据。

## Docker Compose

启动 Docker Desktop 的 Linux 引擎后运行 docker compose up --build，浏览器访问 127.0.0.1:8501，API 仅在内部网络可见。使用 docker compose down 停止。可选 db 配置用于后续开发，须先在 .env 设置独立的 POSTGRES_PASSWORD，再用 docker compose --profile db up -d db 启动空库。尚未接入迁移和任务进程。

## Day 7 本地 PostgreSQL

本工作区的 PostgreSQL 17 独立于 Docker，监听 127.0.0.1:55437。连接参数保存在未纳入版本控制的 .env。开发库使用本机初始化账号，仅用于开发迁移，不能作为生产应用身份。Compose 的 db 是独立空库，切换环境不会同步数据。

本机重启后从仓库根目录启动已有实例（已运行时跳过）：

```powershell
$ctl = '.tools/pg/node_modules/@embedded-postgres/windows-x64/native/bin/pg_ctl.exe'
& $ctl -D .tools/pgdata -l "$pwd/.tools/pglocal.log" -o "-h 127.0.0.1 -p 55437" -w start
```

停止此实例使用 `& $ctl -D .tools/pgdata -w stop`。本机 .tools/pgdata 是持久数据目录，不能当作依赖缓存清除。其他机器请自行准备空的 PostgreSQL 17 数据库 crossr_dev，在 .env 中设置 CROSSR_DATABASE_URL 并按实际端口调整。密码中的 URL 特殊字符须编码。

```powershell
.venv/Scripts/alembic.exe upgrade head
.venv/Scripts/alembic.exe check
.venv/Scripts/python.exe -m ecom_agent.persistence.seed
.venv/Scripts/python.exe -m pytest -q
```

样例仅写入本机 crossr_dev。SC-T1 中的 72 件为固定验收预期，并非实际计算结果。未设置数据库地址时集成测试跳过。当前 Web 入口仍只展示模块清单。数据库角色管理函数只供可信初始化流程调用，不提供对外授权接口。

## Day 9 离线任务服务

先完成 Day 7 的数据库迁移与样例初始化。在项目根目录的 PowerShell 中启动本机 API（单独使用 8001 端口）：

```powershell
$env:CROSSR_DEMO_TOKEN = [guid]::NewGuid().ToString("N")
.venv/Scripts/python.exe -m uvicorn ecom_agent.api.main:app --host 127.0.0.1 --port 8001 --no-access-log
```

联调客户端必须使用同一个本地令牌作为 Bearer 凭据。也可以在本机 .env 中设置至少 32 字符的随机 CROSSR_DEMO_TOKEN，并省略上面的环境变量赋值。不要提交令牌。默认关闭该开发身份；只映射样例 planner，不提供生产登录。另开终端启动后台进程：

```powershell
.venv/Scripts/python.exe -m ecom_agent.jobs.worker
```

API 与 worker 各按 Ctrl+C 停止。GET /health/ready 仅检查数据库迁移，不能代表后台进程在线。访问 [本地接口文档](http://127.0.0.1:8001/docs)，业务前缀 /platform/v1。

1. GET /me 获取授权店铺 id。POST /runs 带 Idempotency-Key 请求头，选择 supply_chain、填写 store_id、as_of 与 inputs（例如 {"inbound":15}）。只执行固定 DEMO-01 仓库样例，观察日仅作记录。相同键换参数返回 409。
2. GET /runs/{run_id} 查看 queued、running、finished 或 failed。GET /runs/{run_id}/results 获取结果和证据 ID。默认在途 15 时建议 72 件，使用新请求键改为 0 时建议 96 件。证据中 source 为原始样例，inputs 为本次模拟覆盖值。
3. POST /runs/{run_id}/resume 只接受可重试失败及当前 revision。POST /runs/{run_id}/reviews 要求 approver 权限，默认 planner 不允许。所有复核仅在本地留痕。

其他业务模块尚未接入任务执行。模型与采集仅定义适配接口，默认未连接。现有 Compose 不启动 worker；以上步骤为本机开发流程。

## 目录

- apps/web：Streamlit 入口。
- src/ecom_agent：api、contexts、shared、jobs、adapters 和 persistence。jobs 与 adapters 待实现。
- migrations：Alembic 迁移；tests/integration：本地数据库集成测试。
- tests/unit：基础检查。docs：需求、架构和交互原型。

