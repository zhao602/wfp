# wfp-sdk-ts —— 工作流编排平台嵌入 SDK（TypeScript）

> 版本 0.1.0｜契约金档：
> [docs/sdk-contract.md](https://github.com/zhao602/wfp/blob/main/docs/sdk-contract.md)（冻结）
> ｜零运行时依赖（仅宿主全局 `fetch` / `ReadableStream` / `AbortSignal`）
> ｜运行环境：Node ≥18 或现代浏览器
> ｜Python 对应物：[`wfp-sdk`](https://pypi.org/project/wfp-sdk/)（PyPI）
> ｜许可：Apache-2.0（随包分发）。

## 安装

```bash
npm install wfp-sdk-ts
```

## 30 行端到端

```ts
import { WorkflowClient, WfpValidationError } from "wfp-sdk-ts";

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
    inputs: { raw_data: rows },   // 可选：初始共享状态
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

## 方法面（严格 3 方法）

| TS 方法 | 端点 |
|---|---|
| `submitDefinition(yamlText)` | `POST /api/v1/workflows` |
| `startInstance(definitionId, yamlText, opts?)` | `POST /api/v1/instances` |
| `streamEvents(instanceId, opts?)`（AsyncGenerator） | `GET /api/v1/instances/{id}/events/stream` |

wire 字段 snake_case 逐字透传（`definition_id` / `instance_id` /
`event_type`…），与平台路由响应逐字一致；平台响应只增字段时旧版 SDK
类型不破。

## 错误层级

| 异常 | HTTP | 典型码 |
|---|---|---|
| `WfpError`（基类：`code`/`message`/`details`/`httpStatus`） | — | — |
| `WfpValidationError` | 422 | `WF_VALIDATION_FAILED`（`details.issues` 同构清单） |
| `WfpStateConflictError` | 409 | `INSTANCE_CANCEL_CONFLICT` 等 |
| `WfpNotFoundError` | 404 | `INSTANCE_NOT_FOUND` / `WF_NOT_FOUND` |
| `WfpAuthError` | 401·403 | `AUTH_*` |
| `WfpTransportError` | —（不发 HTTP） | 合成码 `TRANSPORT_ERROR`（网络失败/超时统一包装） |

## 订阅语义注记

- SSE 订阅走 `fetch + ReadableStream` 手解帧（浏览器 `EventSource` 不可带
  `Authorization` 头）；`token` 以 `Authorization: Bearer` 头发送，
  **订阅请求同带头**。
- `streamEvents` **不设读超时**（事件可能稀疏；fetch 无法区分连接/读
  超时）；仅消费方 `signal`（`AbortSignal`）可中断。
- **404 竞态**：订阅先于实例落账时服务端返回 404——SDK 不内建重试
  （镜像 Python 版），调用方须以短退避重试订阅窗口。

## 相关文档

- [docs/sdk-ts.md](https://github.com/zhao602/wfp/blob/main/docs/sdk-ts.md) ——
  快速开始 / 契约镜像声明 / e2e 冒烟 / 多副本订阅一致性实测
- [docs/sdk-contract.md](https://github.com/zhao602/wfp/blob/main/docs/sdk-contract.md) ——
  SDK 契约金档（冻结）
- [`wfp-sdk`](https://pypi.org/project/wfp-sdk/) —— Python 版（9 方法面）
