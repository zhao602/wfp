# C2 宿主 Demo（examples/host-demo/）

c-series C2「宿主 Demo」：**约 200 行假 SaaS**——自有登录、自有界面，引擎在背后。
浏览器用户只见到「Acme 数据工坊」；工作流提交、触发、事件订阅、结果获取全部经
`wfp-sdk`（PyPI 安装的 0.3.1）完成，不含平台任何 UI。

## 架构

```
浏览器 ──(cookie 会话)──> 假 SaaS(FastAPI, 本目录) ──(wfp_sdk + 平台令牌)──> 编排引擎
         demo/demo123                              WFP_BASE_URL/WFP_TOKEN(服务端 env)
```

| 层 | 文件 | 行数 | 说明 |
|---|---|---|---|
| 假 SaaS 后端 | `app.py` | ~230 | 登录/会话守卫 + 引擎代理（提交/触发/状态/SSE/结果） |
| 假 SaaS 界面 | `static/index.html` | ~150 | 单页原生 JS：登录 → 表单 → 实时事件 → 结果 |
| 演示工作流 | `app.py` 内嵌 `DEMO_YAML` | — | code 节点纯计算（免 LLM；平台需 `CODE_NODE_ENABLED=true`） |

宿主与引擎的边界：宿主身份体系（内存用户表）与平台鉴权完全隔离；平台令牌只落
宿主服务端环境变量，浏览器永远接触不到引擎凭据。

## 一键起栈（Docker）

```bash
# 前置：仓库根目录已构建 orchestration-platform:0.3.1 镜像
cd examples/host-demo
docker compose up -d --build
# 浏览器打开 http://127.0.0.1:8320 （登录 demo / demo123）
# 收摊：docker compose down（数据落 demo-data 卷，down -v 连卷清）
```

栈内两服务（均回环绑定，仅本机可访问）：

| 服务 | 端口 | 说明 |
|---|---|---|
| `platform` | 127.0.0.1:8310 | 引擎（local_file 存储，免 PostgreSQL；code 节点开） |
| `host-demo` | 127.0.0.1:8320 | 假 SaaS（本目录镜像 `wfp-host-demo:0.3.1`） |

演示态为治理降级配置（`RBAC_ENABLED=false` + `TENANT_ISOLATION_ENABLED=false`，
与 `tests/conftest.py` 测试基线同配方）——演示栈免鉴权；宿主仍按生产架构持有
平台令牌（`WFP_TOKEN` 服务端注入，浏览器不可见），生产开启 RBAC 时同一份宿主
代码无需改动（SDK 契约：租户身份随令牌解析）。

## 本地裸跑（不用 Docker）

```bash
pip install -r requirements.txt
# 起平台（仓库根，另开终端；CODE_NODE_ENABLED=true 必须开）
uvicorn orchestration_platform.api.application_factory:create_app --factory --port 8310 \
  && # 需 env：CODE_NODE_ENABLED=true STORAGE_BACKEND=local_file ...
uvicorn app:app --port 8320   # 本目录
```

## 单测

`tests/unit/test_host_demo.py`：登录/会话守卫/提交触发链/SSE 帧格式（引擎交互经
FakeWorkflowClient 注入，零网络依赖）：

```bash
python -m pytest tests/unit/test_host_demo.py -q
```

## 3 分钟视频分镜（C2 交付物）

| 时间 | 镜头 | 台词要点 |
|---|---|---|
| 0:00–0:20 | `docker compose up -d --build` 终端 | 「两条命令起完整演示栈」 |
| 0:20–0:40 | 浏览器开 127.0.0.1:8320，登录 demo/demo123 | 「这是一个独立产品 Acme 数据工坊，有自己的账号体系」 |
| 0:40–1:20 | 填 payload/base，点「提交计算」 | 「用户只看到一个计算任务提交」 |
| 1:20–2:00 | 事件列表滚动 → 状态徽标变绿 | 「背后是编排引擎在执行工作流：触发器 → code 节点，事件实时订阅（SSE）」 |
| 2:00–2:30 | 结果卡片显示 echo/doubled | 「结果按工作流 outputs 契约回传，宿主 200 行代码接完了提交到订阅全链路」 |
| 2:30–3:00 | 切到 `app.py` 滚动几秒 + 引擎侧 `docker ps` | 「全部交互经 wfp-sdk 完成，平台 UI 零出现——这就是『引擎在背后』」 |
