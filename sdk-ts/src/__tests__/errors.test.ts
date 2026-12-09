import { describe, expect, it } from "vitest";
import {
  AUTH_DENIED,
  AUTH_TOKEN_MISSING,
  INSTANCE_NOT_FOUND,
  TRANSPORT_ERROR,
  WF_VALIDATION_FAILED,
  WfpAuthError,
  WfpError,
  WfpNotFoundError,
  WfpStateConflictError,
  WfpTransportError,
  WfpValidationError,
  errorFromResponse,
} from "../errors";

describe("errorFromResponse", () => {
  it("W3 顶层形态：code/message/details 提取，httpStatus 透传", () => {
    const error = errorFromResponse(409, {
      code: "STATE_INSTANCE_RUNNING",
      message: "实例运行中",
      details: { status: "running" },
    });
    expect(error).toBeInstanceOf(WfpStateConflictError);
    expect(error.code).toBe("STATE_INSTANCE_RUNNING");
    expect(error.message).toBe("实例运行中");
    expect(error.details).toEqual({ status: "running" });
    expect(error.httpStatus).toBe(409);
  });

  it("W3 缺 message → 兜底 HTTP {status}", () => {
    const error = errorFromResponse(500, { code: "SOMETHING_NEW" });
    expect(error.message).toBe("HTTP 500");
  });

  it("W2 detail 内嵌对象：code/message/details 提取", () => {
    const error = errorFromResponse(404, {
      detail: {
        code: "WF_NOT_FOUND",
        message: "定义不存在",
        details: { definition_id: "wf_x" },
      },
    });
    expect(error).toBeInstanceOf(WfpNotFoundError);
    expect(error.code).toBe("WF_NOT_FOUND");
    expect(error.message).toBe("定义不存在");
    expect(error.details).toEqual({ definition_id: "wf_x" });
  });

  it("W2 issues 变体（POST /workflows 422）：details={issues}，类 WfpValidationError", () => {
    const issues = [
      { code: "WF_SCHEMA", severity: "error", message: "bad", node_id: "n1" },
    ];
    const error = errorFromResponse(422, { detail: { issues, valid: false } });
    expect(error).toBeInstanceOf(WfpValidationError);
    expect(error.code).toBe("HTTP_422"); // 镜像 Python：issues 变体无 code → 状态兜底合成
    expect(error.details).toEqual({ issues });
  });

  it("W1 裸 detail 字符串 + 404 → 兜底码 INSTANCE_NOT_FOUND", () => {
    const error = errorFromResponse(404, { detail: "实例不存在" });
    expect(error).toBeInstanceOf(WfpNotFoundError);
    expect(error.code).toBe(INSTANCE_NOT_FOUND);
    expect(error.message).toBe("实例不存在");
  });

  it("W1 + 401 → 兜底码 AUTH_TOKEN_MISSING，类 WfpAuthError", () => {
    const error = errorFromResponse(401, { detail: "未认证" });
    expect(error).toBeInstanceOf(WfpAuthError);
    expect(error.code).toBe(AUTH_TOKEN_MISSING);
  });

  it("无 body（JSON 解析失败上游置 null）+ 403 → 兜底码 AUTH_DENIED", () => {
    const error = errorFromResponse(403, null);
    expect(error).toBeInstanceOf(WfpAuthError);
    expect(error.code).toBe(AUTH_DENIED);
    expect(error.message).toBe("HTTP 403");
  });

  it("未知状态 500 + 无码 body → 合成码 HTTP_500", () => {
    const error = errorFromResponse(500, { detail: "boom" });
    expect(error).toBeInstanceOf(WfpError);
    expect(error).not.toBeInstanceOf(WfpValidationError);
    expect(error.code).toBe("HTTP_500");
    expect(error.message).toBe("boom");
  });

  it("未知码透传：SOMETHING_NEW 原样保留", () => {
    const error = errorFromResponse(500, {
      code: "SOMETHING_NEW",
      message: "m",
    });
    expect(error.code).toBe("SOMETHING_NEW");
    expect(error.message).toBe("m");
  });

  it("非对象 body（数组/字符串）→ 兜底合成码", () => {
    expect(errorFromResponse(500, [1, 2]).code).toBe("HTTP_500");
    expect(errorFromResponse(500, "plain").code).toBe("HTTP_500");
  });
});

describe("WfpError 层级", () => {
  it("基类：code/message/details/httpStatus 字段与缺省", () => {
    const error = new WfpError("C1", "m1");
    expect(error.code).toBe("C1");
    expect(error.message).toBe("m1");
    expect(error.details).toEqual({});
    expect(error.httpStatus).toBeUndefined();
    expect(error instanceof Error).toBe(true);
  });

  it("toDict 序列化为平台统一错误结构", () => {
    const error = new WfpValidationError("C2", "m2", { issues: [] }, 422);
    expect(error.toDict()).toEqual({
      code: "C2",
      message: "m2",
      details: { issues: [] },
    });
  });

  it("子类 instanceof 基类，name 属性正确", () => {
    const cases: Array<[WfpError, string]> = [
      [new WfpValidationError("C", "m"), "WfpValidationError"],
      [new WfpStateConflictError("C", "m"), "WfpStateConflictError"],
      [new WfpNotFoundError("C", "m"), "WfpNotFoundError"],
      [new WfpAuthError("C", "m"), "WfpAuthError"],
      [new WfpTransportError("C", "m"), "WfpTransportError"],
    ];
    for (const [error, name] of cases) {
      expect(error).toBeInstanceOf(WfpError);
      expect(error.name).toBe(name);
    }
  });

  it("vendored 码值冻结（抽查）", () => {
    expect(TRANSPORT_ERROR).toBe("TRANSPORT_ERROR");
    expect(WF_VALIDATION_FAILED).toBe("WF_VALIDATION_FAILED");
    expect(INSTANCE_NOT_FOUND).toBe("INSTANCE_NOT_FOUND");
  });
});
