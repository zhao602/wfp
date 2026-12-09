// =============================================================================
// wfp-sdk-ts 包出口（src/index.ts）
//
// 职责：公开面收敛导出（客户端 + 异常家族 + SSE 帧解析 + 数据模型类型）。
// 纪律：
//   1. 零 import orchestration_platform（B2 验收「不泄漏内部模块」沿承）；
//   2. 严格 3 方法面（提交/触发/订阅）——Python 版的 validate/get_instance/
//      wait_for_completion/poll_events/cancel/get_results 与其专属
//      CLIENT_TIMEOUT/WfpTimeoutError 不在 TS 面内（C6 用户裁决）。
// =============================================================================

export { WorkflowClient } from "./client.js";
export type {
  FetchLike,
  StartInstanceOptions,
  StreamEventsOptions,
  WorkflowClientOptions,
} from "./client.js";

export {
  AUTH_DENIED,
  AUTH_TOKEN_EXPIRED,
  AUTH_TOKEN_FORMAT_UNSUPPORTED,
  AUTH_TOKEN_INVALID,
  AUTH_TOKEN_MISSING,
  INSTANCE_CANCEL_CONFLICT,
  INSTANCE_NOT_FOUND,
  INSTANCE_NOT_WAITING_REVIEW,
  STATE_CHECKPOINT_NOT_FOUND,
  STATE_INSTANCE_RUNNING,
  TRANSPORT_ERROR,
  WF_COMPILATION_TIMEOUT,
  WF_INSTANCE_SUSPENDED,
  WF_NOT_FOUND,
  WF_VALIDATION_FAILED,
  WfpAuthError,
  WfpError,
  WfpNotFoundError,
  WfpStateConflictError,
  WfpTransportError,
  WfpValidationError,
  errorFromResponse,
} from "./errors.js";
export type { WfpDetails } from "./errors.js";

export { STREAM_END, parseSseLine } from "./sse.js";
export type { SseFrame } from "./sse.js";

export type {
  DefinitionSubmission,
  ExecutionEvent,
  InstanceInfo,
  SourceLocation,
  ValidationIssue,
} from "./models.js";
