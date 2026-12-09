// =============================================================================
// wfp-sdk-ts 最小客户端（src/client.ts）
//
// 职责：WorkflowClient 严格 3 方法面（提交/触发/订阅；docs/sdk-contract.md
//       §1 之 submit_definition / start_instance / stream_events 的 TS 镜像）。
//       仅依赖宿主 fetch，零平台 import。
// 镜像源：sdk/wfp_sdk/client.py（语义逐条一致）。
// 纪律：
//   1. 终态集合与后端 _TERMINAL_STATUSES 逐字一致（client 侧常量，防泄漏）；
//   2. SSE 订阅走 fetch + ReadableStream 手解帧——浏览器 EventSource 不可带
//      Authorization 头（契约 §3 鉴权约束），故不用 EventSource；
//   3. SSE 订阅不设读超时（事件可能稀疏；fetch 无法区分连接/读超时）；
//      仅消费方 signal 可中断；
//   4. 网络异常统一包装 WfpTransportError（合成码 TRANSPORT_ERROR）；
//      消费方主动 abort（AbortError）原样抛出不包装。
// =============================================================================

import {
  TRANSPORT_ERROR,
  WfpError,
  WfpTransportError,
  errorFromResponse,
} from "./errors.js";
import type {
  DefinitionSubmission,
  ExecutionEvent,
  InstanceInfo,
} from "./models.js";
import { parseSseLine } from "./sse.js";

const API_PREFIX = "/api/v1";
const DEFAULT_TIMEOUT_MS = 30_000;

/** 宿主 fetch 注入点（测试可替换；默认走宿主全局 fetch）。 */
export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

/** 客户端构造项。 */
export interface WorkflowClientOptions {
  /** 平台地址（如 http://127.0.0.1:8310；尾斜杠容忍）。 */
  baseUrl: string;
  /** 预签发访问令牌（发送 Authorization: Bearer 头；租户身份随令牌解析，
   * SDK 不设租户参数——契约 §3）。 */
  token?: string;
  /** 普通请求超时毫秒数（SSE 订阅不受限）。默认 30000。 */
  timeoutMs?: number;
  /** fetch 实现注入点（测试用 mock；省略走宿主全局 fetch）。 */
  fetchImpl?: FetchLike;
}

/** startInstance 可选项。 */
export interface StartInstanceOptions {
  /** 初始共享状态（空对象省略——镜像 Python `if inputs:` 真值语义）。 */
  inputs?: Record<string, unknown>;
  /** 业务类别（经后端 trigger_type 通道传递——契约 §1 映射约定；空串省略）。 */
  businessCategory?: string;
}

/** streamEvents 可选项。 */
export interface StreamEventsOptions {
  /** 中断信号（触发后迭代终止，AbortError 原样抛出）。 */
  signal?: AbortSignal;
}

function describeError(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    (error as { name?: unknown }).name === "AbortError"
  );
}

export class WorkflowClient {
  /** 终态集合（与后端 execution_instance_router._TERMINAL_STATUSES 一致）。 */
  static readonly TERMINAL_STATUSES: readonly string[] = [
    "succeeded",
    "failed",
    "rolled_back",
    "cancelled",
  ];

  private readonly baseUrl: string;
  private readonly baseHeaders: Record<string, string>;
  private readonly timeoutMs: number;
  private readonly fetchImpl: FetchLike;

  constructor(options: WorkflowClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    const headers: Record<string, string> = {};
    if (options.token) {
      headers["Authorization"] = `Bearer ${options.token}`;
    }
    this.baseHeaders = headers;
    this.timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    this.fetchImpl =
      options.fetchImpl ??
      ((input: string, init?: RequestInit) => fetch(input, init));
  }

  // ------------------------------------------------------------------
  // 内部
  // ------------------------------------------------------------------

  private async responseToError(response: Response): Promise<WfpError> {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    return errorFromResponse(response.status, body);
  }

  private async requestJson<T>(
    method: string,
    path: string,
    body?: Record<string, unknown>,
  ): Promise<T> {
    const headers: Record<string, string> = { ...this.baseHeaders };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    let response: Response;
    try {
      response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(this.timeoutMs),
      });
    } catch (error) {
      throw new WfpTransportError(
        TRANSPORT_ERROR,
        `网络请求失败: ${describeError(error)}`,
      );
    }
    if (!response.ok) {
      throw await this.responseToError(response);
    }
    return (await response.json()) as T;
  }

  /** 流式读取异常归类：WfpError 与主动 abort 原样抛出，其余包装传输异常。 */
  private classifyStreamError(
    error: unknown,
    fallbackMessage: string,
  ): unknown {
    if (error instanceof WfpError) {
      return error;
    }
    if (isAbortError(error)) {
      return error;
    }
    return new WfpTransportError(
      TRANSPORT_ERROR,
      `${fallbackMessage}: ${describeError(error)}`,
    );
  }

  // ------------------------------------------------------------------
  // 提交域
  // ------------------------------------------------------------------

  /** 提交工作流定义；校验未通过抛 WfpValidationError（issues 同构）。 */
  async submitDefinition(yamlText: string): Promise<DefinitionSubmission> {
    return await this.requestJson<DefinitionSubmission>(
      "POST",
      `${API_PREFIX}/workflows`,
      { yaml_text: yamlText },
    );
  }

  // ------------------------------------------------------------------
  // 实例域
  // ------------------------------------------------------------------

  /** 触发工作流执行（后台异步运行，返回 instance_id 即受理成功）。 */
  async startInstance(
    definitionId: string,
    yamlText: string,
    options?: StartInstanceOptions,
  ): Promise<InstanceInfo> {
    const body: Record<string, unknown> = {
      definition_id: definitionId,
      yaml_text: yamlText,
    };
    if (options?.inputs && Object.keys(options.inputs).length > 0) {
      body["inputs"] = options.inputs;
    }
    if (options?.businessCategory) {
      body["trigger_type"] = options.businessCategory;
    }
    return await this.requestJson<InstanceInfo>(
      "POST",
      `${API_PREFIX}/instances`,
      body,
    );
  }

  // ------------------------------------------------------------------
  // 订阅域
  // ------------------------------------------------------------------

  /** SSE 订阅实例事件（异步生成器；终态收尾帧后迭代自然结束）。
   *
   * 注意：SSE 订阅不设读超时（事件可能稀疏）；消费方 break/return 即断流
   * （finally 释放并取消底层数据流）；主动 abort 时 AbortError 原样抛出。
   */
  async *streamEvents(
    instanceId: string,
    options?: StreamEventsOptions,
  ): AsyncGenerator<ExecutionEvent, void, undefined> {
    let response: Response;
    try {
      response = await this.fetchImpl(
        `${this.baseUrl}${API_PREFIX}/instances/${encodeURIComponent(instanceId)}/events/stream`,
        {
          method: "GET",
          headers: this.baseHeaders,
          signal: options?.signal,
        },
      );
    } catch (error) {
      throw this.classifyStreamError(error, "SSE 订阅请求失败");
    }
    if (!response.ok) {
      throw await this.responseToError(response);
    }
    const body = response.body;
    if (!body) {
      throw new WfpTransportError(TRANSPORT_ERROR, "SSE 响应无数据流");
    }
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        let newlineIndex = buffer.indexOf("\n");
        while (newlineIndex !== -1) {
          const line = buffer.slice(0, newlineIndex);
          buffer = buffer.slice(newlineIndex + 1);
          const frame = parseSseLine<ExecutionEvent>(line);
          if (frame.kind === "stream_end") {
            return;
          }
          if (frame.kind === "event") {
            yield frame.event;
          }
          newlineIndex = buffer.indexOf("\n");
        }
      }
      buffer += decoder.decode();
      if (buffer.trim().length > 0) {
        const frame = parseSseLine<ExecutionEvent>(buffer);
        if (frame.kind === "stream_end") {
          return;
        }
        if (frame.kind === "event") {
          yield frame.event;
        }
      }
    } catch (error) {
      throw this.classifyStreamError(error, "SSE 流读取失败");
    } finally {
      reader.releaseLock();
      void body.cancel().catch(() => undefined);
    }
  }
}
