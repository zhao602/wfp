import { describe, expect, it, vi } from "vitest";
import { WorkflowClient } from "../client";
import type { FetchLike } from "../client";
import {
  AUTH_TOKEN_MISSING,
  STATE_INSTANCE_RUNNING,
  TRANSPORT_ERROR,
  WfpAuthError,
  WfpError,
  WfpNotFoundError,
  WfpStateConflictError,
  WfpTransportError,
  WfpValidationError,
} from "../errors";

const encoder = new TextEncoder();

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function sseResponse(chunks: string[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function eventFrame(event: Record<string, unknown>): string {
  return `data: ${JSON.stringify(event)}\n\n`;
}

function streamEndFrame(instanceId: string): string {
  return `data: ${JSON.stringify({
    event_type: "STREAM_END",
    instance_id: instanceId,
  })}\n\n`;
}

async function collectEvents(
  client: WorkflowClient,
  instanceId: string,
): Promise<string[]> {
  const eventIds: string[] = [];
  for await (const event of client.streamEvents(instanceId)) {
    eventIds.push(event.event_id);
  }
  return eventIds;
}

describe("WorkflowClient 构造与请求基座", () => {
  it("尾斜杠归一：baseUrl 去尾斜杠后拼 API 前缀", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(
          jsonResponse(200, { definition_id: "wf", definition_version: 1 }),
        ),
    );
    const client = new WorkflowClient({ baseUrl: "http://host///", fetchImpl });
    await client.submitDefinition("x: 1");
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://host/api/v1/workflows");
  });

  it("token → Authorization: Bearer；无 token → 不设头", async () => {
    const withToken = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(jsonResponse(200, { definition_id: "wf" })),
    );
    await new WorkflowClient({
      baseUrl: "http://host",
      token: "t123",
      fetchImpl: withToken,
    }).submitDefinition("x");
    expect(withToken.mock.calls[0]?.[1]?.headers).toMatchObject({
      Authorization: "Bearer t123",
    });

    const withoutToken = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(jsonResponse(200, { definition_id: "wf" })),
    );
    await new WorkflowClient({
      baseUrl: "http://host",
      fetchImpl: withoutToken,
    }).submitDefinition("x");
    expect(withoutToken.mock.calls[0]?.[1]?.headers).not.toHaveProperty(
      "Authorization",
    );
  });

  it("POST 请求体：Content-Type application/json + JSON 序列化", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(jsonResponse(200, { definition_id: "wf" })),
    );
    await new WorkflowClient({ baseUrl: "http://host", fetchImpl })
      .submitDefinition("id: wf_demo");
    const init = fetchImpl.mock.calls[0]?.[1];
    expect(init?.method).toBe("POST");
    expect(init?.headers).toMatchObject({ "Content-Type": "application/json" });
    expect(JSON.parse(String(init?.body))).toEqual({ yaml_text: "id: wf_demo" });
  });

  it("fetch 网络异常 → WfpTransportError（TRANSPORT_ERROR）", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.reject(new TypeError("fetch failed"));
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    await expect(client.submitDefinition("x")).rejects.toMatchObject({
      name: "WfpTransportError",
      code: TRANSPORT_ERROR,
    });
  });

  it("TERMINAL_STATUSES 与后端逐字一致", () => {
    expect(WorkflowClient.TERMINAL_STATUSES).toEqual([
      "succeeded",
      "failed",
      "rolled_back",
      "cancelled",
    ]);
  });
});

describe("submitDefinition", () => {
  it("成功：POST /api/v1/workflows，解析回执", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(
          jsonResponse(200, {
            definition_id: "wf_demo",
            definition_version: 3,
          }),
        ),
    );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const submission = await client.submitDefinition("id: wf_demo\n");
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://host/api/v1/workflows");
    expect(submission.definition_id).toBe("wf_demo");
    expect(submission.definition_version).toBe(3);
  });

  it("422 校验失败 → WfpValidationError，details.issues 同构", async () => {
    const issues = [
      { code: "WF_SCHEMA", severity: "error", message: "非法结构", node_id: "n1" },
    ];
    const fetchImpl: FetchLike = () =>
      Promise.resolve(jsonResponse(422, { detail: { issues, valid: false } }));
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const error = await client.submitDefinition("bad").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WfpValidationError);
    if (error instanceof WfpValidationError) {
      expect(error.httpStatus).toBe(422);
      expect(error.details).toEqual({ issues });
    }
  });

  it("404 → WfpNotFoundError", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(jsonResponse(404, { detail: "不存在" }));
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    await expect(client.submitDefinition("x")).rejects.toBeInstanceOf(
      WfpNotFoundError,
    );
  });
});

describe("startInstance", () => {
  it("成功：POST /api/v1/instances，inputs 与 businessCategory→trigger_type 映射", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(
          jsonResponse(200, {
            instance_id: "inst_1",
            definition_id: "wf_demo",
            status: "running",
            started_at: "2026-12-08T00:00:00Z",
          }),
        ),
    );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const info = await client.startInstance("wf_demo", "id: wf_demo\n", {
      inputs: { q: 1 },
      businessCategory: "demo",
    });
    expect(info.instance_id).toBe("inst_1");
    expect(info.status).toBe("running");
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://host/api/v1/instances");
    const body = JSON.parse(
      String(fetchImpl.mock.calls[0]?.[1]?.body),
    ) as Record<string, unknown>;
    expect(body).toEqual({
      definition_id: "wf_demo",
      yaml_text: "id: wf_demo\n",
      inputs: { q: 1 },
      trigger_type: "demo",
    });
  });

  it("最小参数：body 仅 definition_id + yaml_text", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(
          jsonResponse(200, { instance_id: "inst_1", status: "queued" }),
        ),
    );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    await client.startInstance("wf_demo", "y");
    const body = JSON.parse(
      String(fetchImpl.mock.calls[0]?.[1]?.body),
    ) as Record<string, unknown>;
    expect(body).toEqual({ definition_id: "wf_demo", yaml_text: "y" });
  });

  it('空 inputs {} 与空 businessCategory "" 省略（Python 真值镜像）', async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(
          jsonResponse(200, { instance_id: "inst_1", status: "queued" }),
        ),
    );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    await client.startInstance("wf_demo", "y", {
      inputs: {},
      businessCategory: "",
    });
    const body = JSON.parse(
      String(fetchImpl.mock.calls[0]?.[1]?.body),
    ) as Record<string, unknown>;
    expect(body).toEqual({ definition_id: "wf_demo", yaml_text: "y" });
    expect(body).not.toHaveProperty("inputs");
    expect(body).not.toHaveProperty("trigger_type");
  });

  it("409 状态冲突 → WfpStateConflictError（STATE_INSTANCE_RUNNING 透传）", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        jsonResponse(409, {
          detail: { code: STATE_INSTANCE_RUNNING, message: "运行中", details: {} },
        }),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const error = await client
      .startInstance("wf", "y")
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WfpStateConflictError);
    if (error instanceof WfpStateConflictError) {
      expect(error.code).toBe(STATE_INSTANCE_RUNNING);
    }
  });

  it("401 → WfpAuthError（兜底码 AUTH_TOKEN_MISSING）", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(jsonResponse(401, { detail: "未认证" }));
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const error = await client
      .startInstance("wf", "y")
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WfpAuthError);
    if (error instanceof WfpAuthError) {
      expect(error.code).toBe(AUTH_TOKEN_MISSING);
    }
  });
});

describe("streamEvents", () => {
  it("事件产出至 STREAM_END，收尾帧不产出，迭代自然结束", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        sseResponse([
          eventFrame({ event_id: "e1", instance_id: "i1", event_type: "A" }),
          eventFrame({ event_id: "e2", instance_id: "i1", event_type: "B" }),
          streamEndFrame("i1"),
        ]),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const eventIds = await collectEvents(client, "i1");
    expect(eventIds).toEqual(["e1", "e2"]);
  });

  it("请求 URL 与鉴权头", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(sseResponse([streamEndFrame("i1")])),
    );
    const client = new WorkflowClient({
      baseUrl: "http://host",
      token: "tk",
      fetchImpl,
    });
    await collectEvents(client, "i1");
    expect(fetchImpl.mock.calls[0]?.[0]).toBe(
      "http://host/api/v1/instances/i1/events/stream",
    );
    expect(fetchImpl.mock.calls[0]?.[1]?.headers).toMatchObject({
      Authorization: "Bearer tk",
    });
  });

  it("instanceId URL 编码", async () => {
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(sseResponse([streamEndFrame("a b")])),
    );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    await collectEvents(client, "a b");
    expect(fetchImpl.mock.calls[0]?.[0]).toContain(
      "/api/v1/instances/a%20b/events/stream",
    );
  });

  it("跨 chunk 断帧重组（帧在 JSON 中间切断）", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        sseResponse([
          'data: {"event_id": "e1", "inst',
          'ance_id": "i1", "event_type": "A"}\n',
          "\n",
          streamEndFrame("i1"),
        ]),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const eventIds = await collectEvents(client, "i1");
    expect(eventIds).toEqual(["e1"]);
  });

  it("非 data 行与 malformed 帧跳过", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        sseResponse([
          ": keep-alive\n",
          "data: {broken\n",
          eventFrame({ event_id: "e1", instance_id: "i1", event_type: "A" }),
          streamEndFrame("i1"),
        ]),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const eventIds = await collectEvents(client, "i1");
    expect(eventIds).toEqual(["e1"]);
  });

  it("尾部残留缓冲 flush（末帧无换行直接关流）", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        sseResponse([
          eventFrame({ event_id: "e1", instance_id: "i1", event_type: "A" }),
          'data: {"event_id": "e2", "instance_id": "i1", "event_type": "B"}',
        ]),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const eventIds = await collectEvents(client, "i1");
    expect(eventIds).toEqual(["e1", "e2"]);
  });

  it("404 → WfpNotFoundError", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(jsonResponse(404, { detail: "实例不存在" }));
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    await expect(collectEvents(client, "missing")).rejects.toBeInstanceOf(
      WfpNotFoundError,
    );
  });

  it("500 W3 错误体 → 同构 WfpError", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        jsonResponse(500, { code: "SOMETHING_NEW", message: "boom" }),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const error = await collectEvents(client, "i1").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WfpError);
    if (error instanceof WfpError) {
      expect(error.code).toBe("SOMETHING_NEW");
    }
  });

  it("响应无 body（body=null）→ WfpTransportError", async () => {
    const fetchImpl: FetchLike = () =>
      Promise.resolve(new Response(null, { status: 200 }));
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const error = await collectEvents(client, "i1").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(WfpTransportError);
  });

  it("流中途异常 → WfpTransportError（TRANSPORT_ERROR）", async () => {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            eventFrame({ event_id: "e1", instance_id: "i1", event_type: "A" }),
          ),
        );
      },
      pull(controller) {
        // 首块消费后连接中断（error 会丢弃未消费队列，故经 pull 触发）
        controller.error(new Error("连接中断"));
      },
    });
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const eventIds: string[] = [];
    const error = await (async () => {
      try {
        for await (const event of client.streamEvents("i1")) {
          eventIds.push(event.event_id);
        }
        return null;
      } catch (e) {
        return e;
      }
    })();
    expect(eventIds).toEqual(["e1"]);
    expect(error).toBeInstanceOf(WfpTransportError);
    if (error instanceof WfpTransportError) {
      expect(error.code).toBe(TRANSPORT_ERROR);
    }
  });

  it("消费方提前 break → 底层流被取消", async () => {
    const cancelSpy = vi.fn();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            eventFrame({ event_id: "e1", instance_id: "i1", event_type: "A" }),
          ),
        );
        controller.enqueue(
          encoder.encode(
            eventFrame({ event_id: "e2", instance_id: "i1", event_type: "B" }),
          ),
        );
      },
      cancel: cancelSpy,
    });
    const fetchImpl: FetchLike = () =>
      Promise.resolve(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    const seen: string[] = [];
    for await (const event of client.streamEvents("i1")) {
      seen.push(event.event_id);
      break;
    }
    expect(seen).toEqual(["e1"]);
    await vi.waitFor(() => expect(cancelSpy).toHaveBeenCalled());
  });

  it("signal 透传至 fetch init", async () => {
    const controller = new AbortController();
    const fetchImpl = vi.fn(
      (_input: string, _init?: RequestInit) =>
        Promise.resolve(sseResponse([streamEndFrame("i1")])),
    );
    const client = new WorkflowClient({ baseUrl: "http://host", fetchImpl });
    for await (const _event of client.streamEvents("i1", {
      signal: controller.signal,
    })) {
      break;
    }
    expect(fetchImpl.mock.calls[0]?.[1]?.signal).toBe(controller.signal);
  });
});
