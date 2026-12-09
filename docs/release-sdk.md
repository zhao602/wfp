# wfp-sdk 发布 runbook（B8b · N3）

> 状态（2026-11-29 复核）：**已发布**——`wfp-sdk` 0.3.0 于 2026-11-24 上传 PyPI
> （wheel 13601B + sdist 13026B，owner zhao602，pypi.org/project/wfp-sdk/）。
> 2026-11-29 复核实测：干净 venv `pip install wfp-sdk==0.3.0`（真实 PyPI）安装 +
> import + 9 方法面全过（§7 验证记录）。已发布元数据两瑕疵在案（PyPI 版本不可删，
> 待 0.3.1 覆盖）：①Homepage/Repository 为仓库更名前旧 URL（重定向可达）；
> ②包内 README 版本头 0.2.0 ≠ 包版本 0.3.0。本 runbook 自此转入「再发布/升级」用途。

## 0. 预检清单（上传前逐项核对）

| # | 项 | 状态 |
|---|---|---|
| 1 | `sdk/pyproject.toml` `[project.urls]` 回填真实 Homepage/Repository（当前为注释占位） | 已回填（2026-11-24；2026-11-26 随仓库更名更新为 `github.com/zhao602/wfp`） |
| 2 | `LICENSE` 版权主体占位替换（法人主体确定后）——占位已随仓库更名同步为 `wfp contributors`（2026-12-02 网页端 `df7a88a`） | 待定 |
| 3 | PyPI 包名 `wfp-sdk` 可用性复核：`curl -s https://pypi.org/pypi/wfp-sdk/json` 应 404 | 2026-11-22 验证可用（404）→ 2026-11-24 起被自有包占用（JSON 200） |
| 4 | 版本三处同步（根 / sdk / web 同一版本号） | v0.2.0 已同步 |
| 5 | 全量门禁绿（pytest 3468 exit 0 / typecheck 13 零新增 / vitest 1007+13） | 2026-11-22 实测绿 |

## 1. 构建（可复现，无需凭据）

```bash
cd sdk
python -m build                 # 产出 dist/wfp_sdk-0.2.0-py3-none-any.whl + .tar.gz
python -m twine check dist/*    # 元数据与 README 渲染校验（应双 Passing）
```

- 工具链：`pip install build twine`（开发机工具，不进运行时依赖）。
- 兜底路径：`python -m pip wheel . --no-deps -w dist`（B2 先例，仅 wheel）。

## 2. 本地验证（干净环境，B8b 实测口径）

```bash
# 干净 venv 安装（仅 wheel 依赖 httpx）
python -m venv %TEMP%\wfp_sdk_venv
%TEMP%\wfp_sdk_venv\Scripts\pip install sdk\dist\wfp_sdk-0.2.0-py3-none-any.whl

# 起平台（免 LLM；demo 用 code 节点，须开 CODE_NODE_ENABLED）
set PYTHONPATH=src
set CODE_NODE_ENABLED=true
uvicorn orchestration_platform.api.application_factory:create_app --factory --port 8310

# 另开终端跑 demo（预期逐步 DEMO STEP n OK，终局 DEMO PASS）
%TEMP%\wfp_sdk_venv\Scripts\python sdk\demo\demo.py --base-url http://127.0.0.1:8310
```

B8b 实测（2026-11-22）：DEMO STEP 1–7 OK，`DEMO PASS`，exit 0。

## 3. TestPyPI 演练（凭据后补）

```bash
# 凭据：TestPyPI 账号 + API token（repo-release.md §4 凭据清单）
python -m twine upload --repository testpypi sdk\dist\*

# 独立环境验证（--index-url 指向 TestPyPI）
pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple wfp-sdk
python sdk\demo\demo.py --base-url http://127.0.0.1:8310
```

## 4. PyPI 正式上传（凭据后补）

```bash
# 同一构建产物直接上传（不重复构建，保证与验证过的产物逐字节一致）
python -m twine upload sdk\dist\*
```

发布后核对：`https://pypi.org/project/wfp-sdk/` 页面可访问；
`curl -s https://pypi.org/pypi/wfp-sdk/json` 应 200。

## 5. 发布后验证与回填

```bash
pip install wfp-sdk                      # 全新环境安装
python sdk\demo\demo.py --base-url http://127.0.0.1:8310   # DEMO PASS
```

- `README.md` 安装段：`pip install wfp-sdk` 状态注记更新（「发布后」→ 直接可用）。
- `sdk/README.md` 安装段：方式一去掉「发布后」限定。
- `CHANGELOG.md`：补 SDK 发布记录行。
- tag：若发布版本与仓库版本一致则复用既有 tag；不一致（如紧急 patch）则按
  repo-release.md §5 节奏补 tag。

## 6. 回滚（PyPI 政策）

- PyPI 版本**不可删除**，只能 yank：`python -m twine ... ` 或网页操作
  `https://pypi.org/manage/project/wfp-sdk/releases/` → yank。
- yank 后 `pip install wfp-sdk` 不再默认命中该版本，已安装环境不受影响；
  已知问题修复后按 PATCH 版本重新上传（`0.2.1`），禁止复用同一版本号重传。

## 7. 发布验证记录

### 0.3.0（2026-11-24 上传；2026-11-29 复核）

- 干净 venv `pip install wfp-sdk==0.3.0`（真实 PyPI，wheel 13601B）：安装成功；
  `import wfp_sdk` OK；`WorkflowClient` 9 方法面全在位；httpx 0.29.0 依赖解析正常。
- 元数据瑕疵（PyPI 版本不可删；已由 0.3.1 覆盖，2026-12-06 上架复核两瑕疵均消）：①Homepage/Repository 为仓库更名前
  旧 URL `wfp-orchestration`（GitHub 重定向仍可达）；②包内 README 版本头 0.2.0 ≠
  包版本 0.3.0（`sdk/README.md` 未随发布同步）。
- §5 发布后动作补账：`CHANGELOG.md` [0.3.0] 段 SDK 发布记录行已补（2026-11-29）。

### 0.3.1（2026-11-29 构建；2026-12-06 上传）

- 动机：覆盖 0.3.0 已发布元数据两瑕疵（Homepage/Repository 更名前旧 URL +
  包内 README 版本头 0.2.0 未随发布同步）。
- 构建：`python -m build --no-isolation --outdir dist .`——sdist 13241B +
  wheel 13757B；`twine check` 双 PASSED；wheel METADATA 核验
  `Version: 0.3.1` + Homepage/Repository=`github.com/zhao602/wfp`。
- 上传：持有者本机 `twine upload dist\wfp_sdk-0.3.1*`（`__token__` 口径，
  凭据不留存本机文件）——2026-12-06T04:36Z 上架成功；PyPI JSON 复核产物
  sha256 与本地构建逐字节一致（wheel
  `774200fdd1f0cabe59b6f55931eca6a79786f0cac782ff2cdeb073fe80e4cf1e` /
  sdist `f8e6e8f330cb5f570f594ccd29133fc7012d60f579c6bbc12ec086a413833e36`）。
- 发布后验证（2026-12-06）：干净 venv `pip install wfp-sdk==0.3.1`
  （真实 PyPI）——安装成功；`import wfp_sdk` OK；契约 9 方法面全在位
  （另有 `close` 上下文管理器生命周期方法）；httpx 0.29.0 依赖解析正常。
- 版本口径（已收口 2026-12-06）：SDK 先行 0.3.1；平台根/web 升位 0.3.1
  （`29a459b`）+ `v0.3.1` tag + GitHub Release（正文引 CHANGELOG 段）+ Docker
  `orchestration-platform:0.3.1`（`e3556b576569`，238MB；容器内 `__version__`
  =0.3.1 冒烟实测）——C1 发行物闭环全项落地（`docs/roadmap-c-series-2026-11.md`）。

### 0.4.0（2026-12-09 构建并上传）

- 动机：随平台 v0.4.0 版本对齐（`f0fdcc1` 三处同步升位）+ 修复 0.3.1 包内两处
  元数据残留（①`wfp_sdk.__version__` 报 0.3.0；②作者旧署名
  `wfp-orchestration contributors`）。
- 构建：`python -m build --no-isolation --outdir dist .`——sdist 13230B +
  wheel 13814B；`twine check` 双 PASSED；wheel METADATA 核验 `Version: 0.4.0` +
  Author=`wfp contributors` + Project-URL 新址；包内 README 版本头 0.4.0 +
  兼容矩阵补行（0.3.0 瑕疵②教训前置规避）。
- 上传（2026-12-09，`__token__` 口径，凭据不留存本机）：两次环境故障实录——
  ①Windows GBK 控制台 × twine rich 进度条 `•`（U+2022）渲染崩溃
  （`UnicodeEncodeError`，上传 0% 中断）→ `PYTHONUTF8=1` + `--non-interactive`
  规避；②IE 层代理 `127.0.0.1:10808` 后端无服务——Python requests（twine）与
  WinInet 全挂死，curl/git/npm 直连不受影响 → `NO_PROXY=*` 强制直连。
  修正后上传成功（此前两次失败尝试经 JSON 探测确认零落盘）。
- PyPI JSON 复核（2026-12-09）：产物 sha256 与本地构建逐字节一致（wheel
  `91f6a86ed156bfe3cf3001ff1e7a128300c543b1d9ed859736bda15bf03d9075` /
  sdist `6fcefe767413b319e31f845d2419e339e9dcd967958b0c5d516dca9ca225bc04`）；
  `info.author`=`wfp contributors`（残留②销项）。
- 发布后验证（2026-12-09）：干净 venv `pip install wfp-sdk==0.4.0`
  （`--index-url https://pypi.org/simple` 显式官方源——本机 pip 全局清华镜像
  同步滞后，首次失败教训入档）——安装成功；`wfp_sdk.__version__`=0.4.0
  （残留①销项）；9 方法面 + `close` 全在位；httpx 0.29.0 解析正常。
- Docker 0.4.0（2026-12-09 同批收口）：`orchestration-platform:0.4.0`
  （`sha256:51715e2bc12a…`，238170705B/238MB；aliyun pip 源构建，口径同 B15）
  ——容器内 `__version__`=0.4.0 冒烟 + 加码真实起服 `/healthz` 200
  （`{"status":"ok"}`）；**仅本地镜像**未推 registry（全仓无 docker push
  先例，用户裁决维持 0.3.1 口径），compose 镜像 tag 已随 `f0fdcc1` 升位。
