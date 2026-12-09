// =============================================================================
// wfp-sdk-ts 错误体系（src/errors.ts）
//
// 职责：与平台错误码同构（docs/sdk-contract.md §2）——vendored 码表子集 +
//       WfpError 异常层级 + 未知码透传 + SDK 本地合成码。
// 镜像源：sdk/wfp_sdk/errors.py（语义逐条一致）。
// 纪律：
//   1. vendored 码值与 orchestration_platform.domain.errors 逐字一致
//      （AUTH_TOKEN_MISSING/AUTH_DENIED 为中间件 wire 值，平台无同名常量）；
//   2. 未知响应码 → WfpError(code=原样字符串) 透传，不丢信息；
//   3. 合成码仅 TRANSPORT_ERROR 一条，仅 SDK 本地产生，平台无
//      TRANSPORT_* 前缀码，永不冲突。
// =============================================================================

// --- 认证（AUTH_*）---
export const AUTH_TOKEN_MISSING = "AUTH_TOKEN_MISSING";
export const AUTH_TOKEN_INVALID = "AUTH_TOKEN_INVALID";
export const AUTH_TOKEN_EXPIRED = "AUTH_TOKEN_EXPIRED";
export const AUTH_TOKEN_FORMAT_UNSUPPORTED = "AUTH_TOKEN_FORMAT_UNSUPPORTED";
export const AUTH_DENIED = "AUTH_DENIED";

// --- 工作流（WF_*）---
export const WF_VALIDATION_FAILED = "WF_VALIDATION_FAILED";
export const WF_NOT_FOUND = "WF_NOT_FOUND";
export const WF_COMPILATION_TIMEOUT = "WF_COMPILATION_TIMEOUT";
export const WF_INSTANCE_SUSPENDED = "WF_INSTANCE_SUSPENDED";

// --- 实例（INSTANCE_*）---
export const INSTANCE_NOT_FOUND = "INSTANCE_NOT_FOUND";
export const INSTANCE_NOT_WAITING_REVIEW = "INSTANCE_NOT_WAITING_REVIEW";
export const INSTANCE_CANCEL_CONFLICT = "INSTANCE_CANCEL_CONFLICT";

// --- 状态（STATE_*）---
export const STATE_INSTANCE_RUNNING = "STATE_INSTANCE_RUNNING";
export const STATE_CHECKPOINT_NOT_FOUND = "STATE_CHECKPOINT_NOT_FOUND";

// --- SDK 本地合成码（永不与平台码冲突）---
export const TRANSPORT_ERROR = "TRANSPORT_ERROR";

/** 平台统一错误 details 形态（宽松：以 wire 为准）。 */
export type WfpDetails = Record<string, unknown>;

// =============================================================================
// 异常层级
// =============================================================================

/** SDK 异常基类：与平台错误体 {code, message, details} 同构。 */
export class WfpError extends Error {
  readonly code: string;
  readonly details: WfpDetails;
  readonly httpStatus?: number;

  constructor(
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ) {
    super(message);
    this.name = "WfpError";
    this.code = code;
    this.details = details ?? {};
    this.httpStatus = httpStatus;
  }

  /** 序列化为平台统一错误结构。 */
  toDict(): { code: string; message: string; details: WfpDetails } {
    return { code: this.code, message: this.message, details: this.details };
  }
}

/** 工作流定义校验未通过（HTTP 422；details.issues 携同构问题清单）。 */
export class WfpValidationError extends WfpError {
  constructor(
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ) {
    super(code, message, details, httpStatus);
    this.name = "WfpValidationError";
  }
}

/** 实例状态冲突（HTTP 409；如 INSTANCE_CANCEL_CONFLICT）。 */
export class WfpStateConflictError extends WfpError {
  constructor(
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ) {
    super(code, message, details, httpStatus);
    this.name = "WfpStateConflictError";
  }
}

/** 资源未找到（HTTP 404）。 */
export class WfpNotFoundError extends WfpError {
  constructor(
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ) {
    super(code, message, details, httpStatus);
    this.name = "WfpNotFoundError";
  }
}

/** 鉴权/授权失败（HTTP 401/403）。 */
export class WfpAuthError extends WfpError {
  constructor(
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ) {
    super(code, message, details, httpStatus);
    this.name = "WfpAuthError";
  }
}

/** 网络传输异常（合成码 TRANSPORT_ERROR，不发 HTTP）。 */
export class WfpTransportError extends WfpError {
  constructor(
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ) {
    super(code, message, details, httpStatus);
    this.name = "WfpTransportError";
  }
}

// HTTP 状态 → 异常类映射（契约 §2.3）
interface WfpErrorConstructor {
  new (
    code: string,
    message: string,
    details?: WfpDetails,
    httpStatus?: number,
  ): WfpError;
}

const STATUS_TO_ERROR: Record<number, WfpErrorConstructor> = {
  422: WfpValidationError,
  409: WfpStateConflictError,
  404: WfpNotFoundError,
  401: WfpAuthError,
  403: WfpAuthError,
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 由非 2xx 响应构造同构异常（wire 三形态兼容解析，契约 §2.2）。
 *
 * 解析顺序：顶层 code（W3）→ detail 内嵌对象（W2，含 POST /workflows
 * 422 变体：detail 即报告体、issues 顶置）→ detail 字符串（W1）→
 * 码缺失兜底合成。未知码原样透传（isomorphic passthrough）。
 * 镜像：sdk/wfp_sdk/errors.py error_from_response。
 */
export function errorFromResponse(
  statusCode: number,
  body: unknown,
): WfpError {
  let code = "";
  let message = "";
  let details: WfpDetails = {};

  if (isRecord(body)) {
    if (typeof body["code"] === "string") {
      // W3 顶层对象（全局异常处理器 / 中间件直出）
      code = body["code"];
      message = String(body["message"] ?? "");
      if (isRecord(body["details"])) {
        details = body["details"];
      }
    } else {
      const detail: unknown = body["detail"];
      if (isRecord(detail)) {
        // W2 detail 内嵌对象（DomainError.to_dict() 经 HTTPException）
        code = String(detail["code"] ?? "");
        message = String(detail["message"] ?? "");
        if (isRecord(detail["details"])) {
          details = detail["details"];
        } else if (detail["issues"] !== undefined && detail["issues"] !== null) {
          // POST /workflows 422 变体：detail 即报告体
          details = { issues: detail["issues"] };
        }
      } else if (typeof detail === "string") {
        // W1 裸 detail 字符串
        message = detail;
      }
    }
  }

  if (!code) {
    // 码缺失兜底（按状态语义合成，保持可编程分支）
    const fallback: Record<number, string> = {
      404: INSTANCE_NOT_FOUND,
      401: AUTH_TOKEN_MISSING,
      403: AUTH_DENIED,
    };
    code = fallback[statusCode] ?? `HTTP_${statusCode}`;
  }

  const errorConstructor =
    STATUS_TO_ERROR[statusCode] ?? WfpError;
  return new errorConstructor(
    code,
    message || `HTTP ${statusCode}`,
    details,
    statusCode,
  );
}
