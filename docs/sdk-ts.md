# TS 嵌入 SDK（c-series C6）

> `wfp-sdk-ts` 0.1.0（仓库内包，`sdk-ts/`）｜契约金档：
> [`docs/sdk-contract.md`](./sdk-contract.md)（冻结，本包为其 TS 镜像）
> ｜Python 对应物：`sdk/wfp_sdk/`（`wfp-sdk` 0.4.0，PyPI）
> ｜npm 发布延后（2026-12-08 裁决①）——无 dist 构建产物，消费方直接引
> `src/`，发布为后续独立小批。

## 1. 快速开始

### 1.1 包形态与环境

- 位置：仓库顶层 `sdk-ts/`（与 `sdk/` 平级），`package.json` name
  `wfp-sdk-ts`、version **0.1.0**、type module；**无构建产物**（未发布，
  直接引 `src/index.ts`，消费方自备 TypeScript ≥5.6 编译）。
- 运行环境：Node ≥18 或现代浏览器——仅依赖宿主全局
  `fetch` / `ReadableStream` / `AbortSignal`，零运行时依赖
  （devDependencies 仅 typescript + vitest）。
- 开发命令（仓库内）：`sdk-ts/` 下 `npm run typecheck`（tsc --noEmit）、
  `npm test`（vitest run，50 例）。

### 1.2 最小示例（提交 → 触发 → 订阅）

```ts
import { WorkflowClient, WfpValidationError } from "./sdk-ts/src";
// 或 monorepo 内 tsconfig paths / file: 本地目录依赖（npm 发布前）

const client = new WorkflowClient({
  baseUrl: "http://127.0.0.1:8310",
  token: process.env.WFP_TOKEN, // 演示态（RBAC 关）可省略；生产必传
  // timeoutMs: 30_000,          // 普通请求超时（默认 30s；SSE 订阅不受限）
});

const yamlText = fs.readFileSync("workflow.yaml", "utf8");

try {
  const submission = await client.submitDefinition(yamlText);
  // → { definition_id, definition_version }（POST /api/v1/workflows）

  const info = await client.startInstance(submission.definition_id, yamlText, {
    inputs: { raw_data: rows },   // 可选：初始共享状态（空对象省略）
    // businessCategory: "crm",   // 可选：经后端 trigger_type 通道
  });
  // → { instance_id, definition_id, status, ... }（POST /api/v1/instances）

  for await (const event of client.streamEvents(info.instance_id)) {
    console.log(event.event_type, event.node_id ?? "");
    // break / return 即断流（finally 释放底层数据流）
  }
  // 终态收尾帧 STREAM_END 不向调用方产出——迭代自然结束
} catch (err) {
  if (err instanceof WfpValidationError) {
    console.error("校验未通过:", err.details.issues); // 同构问题清单
  } else {
    throw err;
  }
}
```

租户身份随令牌解析，SDK 不设租户参数（契约 §3）；`token` 以
`Authorization: Bearer` 头发送，**SSE 订阅请求同带头**——这是订阅走
`fetch + ReadableStream` 手解帧而非浏览器 `EventSource` 的原因
（`EventSource` API 不可带 Authorization 头）。

## 2. 契约镜像声明

本包为 [`docs/sdk-contract.md`](./sdk-contract.md)（冻结）的 **TS 镜像**：
不新增契约、不改金档；镜像源为 `sdk/wfp_sdk/`（语义逐条一致）。
差异面 = Python 9 方法面的**严格子集**（2026-12-08 裁决②，3 方法）：

| TS 方法 | 端点 | Python 对应 | 契约节 |
|---|---|---|---|
| `submitDefinition(yamlText)` | `POST /api/v1/workflows` | `submit_definition` | §1 |
| `startInstance(definitionId, yamlText, opts?)` | `POST /api/v1/instances` | `start_instance` | §1 |
| `streamEvents(instanceId, opts?)`（AsyncGenerator） | `GET /api/v1/instances/{id}/events/stream` | `stream_events` | §5 |

不在 TS 面内（用 Python SDK 或直接 REST）：`validate` /
`get_instance` / `wait_for_completion` / `poll_events` / `cancel` /
`get_results`，及其专属 `CLIENT_TIMEOUT` / `WfpTimeoutError`。

镜像纪律：

- **wire snake_case 逐字透传**（零映射层）：`DefinitionSubmission`
  `{definition_id, definition_version}`、`InstanceInfo`
  `{instance_id, definition_id, status, started_at?, finished_at?}`、
  `ExecutionEvent` `{event_id, instance_id, event_type, node_id?, timestamp?,
  payload?}`、`ValidationIssue`（422 `details.issues` 条目）——字段名与
  平台路由响应逐字一致；平台响应只增字段时旧版 SDK 类型不破。
- **vendored 常量**（client 侧逐字一致、防内部模块泄漏）：错误码子集
  （`AUTH_*` / `WF_*` / `INSTANCE_*` / `STATE_*`）、SDK 本地合成码
  `TRANSPORT_ERROR`（平台无 `TRANSPORT_*` 前缀，永不冲突）、SSE 收尾
  哨兵 `STREAM_END`、终态集合 `WorkflowClient.TERMINAL_STATUSES`
  （`succeeded/failed/rolled_back/cancelled`，与后端
  `_TERMINAL_STATUSES` 一致）。
- 公开面收敛于 `src/index.ts`；零 import `orchestration_platform`。

## 3. 错误处理

### 3.1 wire 三形态（W1-W3）与解析顺序

非 2xx 响应体按契约 §2.2 三形态解析（镜像
`sdk/wfp_sdk/errors.py::error_from_response`，顺序一致）：

| 形态 | 响应体 | 解析 |
|---|---|---|
| W3 顶层对象 | `{"code": "...", "message": "...", "details": {...}}` | 顶层取 code/message/details |
| W2 detail 内嵌对象 | `{"detail": {"code": "...", ...}}` | detail 内取；`POST /workflows` 422 变体（detail 即报告体、issues 顶置）兼容 |
| W1 裸 detail 字符串 | `{"detail": "..."}` | 仅 message，码按状态兜底合成 |

码缺失兜底：404→`INSTANCE_NOT_FOUND`、401→`AUTH_TOKEN_MISSING`、
403→`AUTH_DENIED`、其余→`HTTP_<status>`；未知码**原样透传**
（isomorphic passthrough），不丢信息。

### 3.2 异常层级

| 异常 | HTTP | 典型码 |
|---|---|---|
| `WfpError`（基类：`code`/`message`/`details`/`httpStatus`） | — | — |
| `WfpValidationError` | 422 | `WF_VALIDATION_FAILED`（`details.issues` 同构清单） |
| `WfpStateConflictError` | 409 | `INSTANCE_CANCEL_CONFLICT` 等 |
| `WfpNotFoundError` | 404 | `INSTANCE_NOT_FOUND` / `WF_NOT_FOUND` |
| `WfpAuthError` | 401·403 | `AUTH_*` |
| `WfpTransportError` | —（不发 HTTP） | 合成码 `TRANSPORT_ERROR`（网络失败/超时统一包装） |

### 3.3 订阅语义与 404 竞态注记

- `streamEvents` **不设读超时**（事件可能稀疏；fetch 无法区分连接/读
  超时），仅消费方 `signal`（`AbortSignal`）可中断；主动 abort 时
  `AbortError` 原样抛出不包装。
- **404 竞态**：订阅先于实例落账时服务端返回 404（`WfpNotFoundError`）。
  SDK **不内建重试**（镜像 Python）——调用方须以短退避重试订阅窗口。
  worker 执行模式下提交即同步落账（`INSTANCE_QUEUED` 首事件），实测
  零重试（§5 C1）；若嵌入方自行部署为其他读穿透形态，请保留重试窗口。

## 4. e2e 复现

`sdk-ts/e2e/smoke.mjs`：对运行中的平台跑一遍 3 方法面端到端链路
（submit → start → stream），断言事件流非空、含 `INSTANCE_STARTED`、
末事件 `INSTANCE_COMPLETED`；成功输出 `SMOKE OK ...` 行，exit 0。

前置：`sdk-ts/` 下 `npm install`（tsc 即时编译依赖）；守卫——
`WFP_BASE_URL` 未设置 exit 1、依赖缺失 exit 2（防误绿）。

```powershell
# 方式一（推荐）：harness 拉起 worker 拓扑，对两副本各跑一次
python scripts/verify_multi_replica.py --smoke

# 方式二：手动——自起平台后指向其地址
$env:WFP_BASE_URL = "http://127.0.0.1:8310"; node sdk-ts/e2e/smoke.mjs
```

加载策略：Node 无法直接 import `.ts` 源（src 为无扩展名相对导入），
脚本内即时 `tsc` 编译 `src/index.ts` 为 CJS 至系统临时目录，
`createRequire` 加载，用毕清理——仓库内零构建产物（发布时再补 dist）。

## 5. 多副本订阅一致性

白标交付的隐含要求：多 API 副本负载均衡下，**任意副本可为任意实例
建流**，且同一实例的多路订阅**逐位一致**。`scripts/verify_multi_replica.py`
（worker 模式拓扑，2026-12-09 裁决③）一次性验证三项。

### 5.1 用法与拓扑

```powershell
python scripts/verify_multi_replica.py            # C1/C2/C3 三检查
python scripts/verify_multi_replica.py --smoke    # 同拓扑 + TS smoke ×2
# 参数：--port-a/--port-b（默认 8331/8332）--out --keep-temp
```

拓扑：2 × API 副本（`scripts/perf/_server_main.py`）+ 1 × worker
（`python -m orchestration_platform.worker`），共享
`STORAGE_BACKEND=local_file` 存储根与执行队列（`EXECUTION_QUEUE_DIR`）、
`EXECUTION_MODE=worker`；工作流为 trigger → handle_nulls → aggregate →
display，输入 120 合成行；进程组停机 + 日志落盘，异常入 JSON 退出 1。

| 检查 | 内容 | 判据 |
|---|---|---|
| C1 跨副本订阅（双向） | trigger@B → subscribe@A，trigger@A → subscribe@B | 事件非空、含 `INSTANCE_STARTED`、末事件 `INSTANCE_COMPLETED` |
| C2 双订阅者一致性 | 同一实例两 SSE 流（@A 与 @B 并行） | `event_id` 序列**逐位相同**、均收口 `INSTANCE_COMPLETED` |
| C3 事件序与恰好一次 | 全部 4 条流 | 逐流 `event_id` 唯一、`timestamp` 非降序 |

### 5.2 实测结果（2026-12-09，修复后 3 连跑全 PASS）

环境：Windows 10（10.0.22631）/ Python 3.10.20 / Node v22.23.4 /
local_file 存储 / worker 执行模式 / 端口 8331·8332（单机）。
JSON 归档：`results/multi_replica.json`（03:21:53Z）、
`results/multi_replica_smoke.json`（03:25:21Z）
（`.codeartsdoer/specs/roadmap_c6_embedding_ts/results/`）。

| 检查 | 实测 | 状态 |
|---|---|---|
| C1 双向（b→a：`7a04e352…`；a→b：`eedbf247…`） | 各 **11 事件**全序列 `INSTANCE_QUEUED → INSTANCE_STARTED → (NODE_STARTED, NODE_COMPLETED)×4 → INSTANCE_COMPLETED`；订阅 404 重试 **0**；首事件 `INSTANCE_QUEUED`（提交同步落账） | PASS |
| C2 双订阅者（实例 `394a2b61…`） | 两流各 11 事件，`event_id` 序列**逐位一致**，均收口 `INSTANCE_COMPLETED` | PASS |
| C3 流不变量（4 流） | 逐流 `event_id` 唯一、`timestamp` 非降序 | PASS |
| TS smoke ×2（`--smoke`） | **SMOKE OK ×2**（replica_a `wf_sdk_ts_smoke_1796786736912`/`5d061586…`；replica_b `wf_sdk_ts_smoke_1796786739697`/`317cfc2d…`；各 11 事件全序列） | PASS |

### 5.3 缺陷发现与修复记录（如实）

首轮实跑暴露 C2 缺陷（replica_b 流 10/11 截断：缺 `INSTANCE_COMPLETED`、
前缀逐位一致、干净收尾）——根因为 `event_generator` 的
`is_terminal`/`read_events` 两次独立仓储读竞态，`STREAM_END` 先于已持久化
终端事件发出。经停批上报，2026-12-09 用户裁决「批内最小修复」：终态可见后
重读补发、快照追平已发数才收尾（撕裂读护栏），回归测试 ×2
（`tests/unit/test_instance_read_through.py` §E，修复前必红）；门禁复跑
全绿（全量 pytest 4011 = 4009 + 2 回归、契约零漂移、生成器零变化）。
修复后 3 连跑全 PASS。

### 5.4 口径边界

- **成立范围**：local_file 存储、worker 执行模式、2 API 副本 + 1 worker、
  单机部署下的实测结论。
- **in_process 不适用**（非缺陷）：in_process 下执行事件仅驻执行进程内存
  注册表，跨副本读穿透仓储必空 404——「任意副本可为任意实例建流」仅在
  worker 模式成立（worker 双写事件落账，见 `docs/deploy.md` §10）。
- **未测**：postgres 存储、跨机多副本、3+ 副本——后续批次扩展。

---

相关文档：[sdk-contract.md](./sdk-contract.md)（契约金档）｜
[sdk/README.md](../sdk/README.md)（Python SDK）｜
[deploy.md](./deploy.md)（worker 模式部署）｜
[benchmark.md](./benchmark.md)（c-series C5）｜
[roadmap-c-series-2026-11.md](./roadmap-c-series-2026-11.md)
