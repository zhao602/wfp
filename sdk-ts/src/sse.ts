// =============================================================================
// wfp-sdk-ts SSE 帧解析（src/sse.ts）
//
// 职责：解析平台 text/event-stream 帧（docs/sdk-contract.md §5）：
//       "data: <json>\n\n" 事件帧 + 终态收尾帧
//       data: {"event_type": "STREAM_END", "instance_id": ...}。
// 镜像源：sdk/wfp_sdk/_sse.py（帧格式冻结；STREAM_END 收尾帧不向调用方
//       产出——迭代自然结束）。
// =============================================================================

/** STREAM_END 收尾帧哨兵（与事件对象判别用）。 */
export const STREAM_END = "STREAM_END";

const DATA_PREFIX = "data:";

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 单行 SSE 帧解析结果（三态，镜像 _sse.py 的 dict/STREAM_END/None）。
 * 事件对象类型经泛型参数化（调用方传入目标事件类型，如 ExecutionEvent）。 */
export type SseFrame<TEvent extends object = Record<string, unknown>> =
  | { readonly kind: "event"; readonly event: TEvent }
  | { readonly kind: "stream_end" }
  | { readonly kind: "skip" };

/** 解析单行 SSE 帧。
 *
 * 返回：
 *   {kind: "event"}       —— 事件帧（event 为 JSON 对象）；
 *   {kind: "stream_end"}  —— 终态收尾帧（调用方应结束迭代）；
 *   {kind: "skip"}        —— 非 data 行 / 空 JSON / 解析失败（跳过）。
 *
 * 镜像：sdk/wfp_sdk/_sse.py parse_sse_frame。
 */
export function parseSseLine<TEvent extends object = Record<string, unknown>>(
  line: string,
): SseFrame<TEvent> {
  const stripped = line.trim();
  if (!stripped.startsWith(DATA_PREFIX)) {
    return { kind: "skip" };
  }
  const payload = stripped.slice(DATA_PREFIX.length).trim();
  if (!payload) {
    return { kind: "skip" };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(payload);
  } catch {
    return { kind: "skip" };
  }
  if (isPlainObject(parsed)) {
    if (parsed["event_type"] === STREAM_END) {
      return { kind: "stream_end" };
    }
    return { kind: "event", event: parsed as TEvent };
  }
  return { kind: "skip" };
}
