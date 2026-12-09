import { describe, expect, it } from "vitest";
import { STREAM_END, parseSseLine } from "../sse";
import type { ExecutionEvent } from "../models";

describe("parseSseLine", () => {
  it("事件帧：data 前缀 + JSON 对象 → kind=event，字段透传", () => {
    const frame = parseSseLine(
      'data: {"event_type": "NODE_STARTED", "node_id": "n1"}',
    );
    expect(frame.kind).toBe("event");
    if (frame.kind === "event") {
      expect(frame.event["event_type"]).toBe("NODE_STARTED");
      expect(frame.event["node_id"]).toBe("n1");
    }
  });

  it("泛型参数化：目标事件类型（ExecutionEvent）", () => {
    const frame = parseSseLine<ExecutionEvent>(
      'data: {"event_id": "e1", "instance_id": "i1", "event_type": "NODE_STARTED"}',
    );
    expect(frame.kind).toBe("event");
    if (frame.kind === "event") {
      expect(frame.event.event_id).toBe("e1");
      expect(frame.event.instance_id).toBe("i1");
      expect(frame.event.event_type).toBe("NODE_STARTED");
    }
  });

  it("STREAM_END 收尾帧 → kind=stream_end", () => {
    const frame = parseSseLine(
      'data: {"event_type": "STREAM_END", "instance_id": "i1"}',
    );
    expect(frame.kind).toBe("stream_end");
  });

  it("大小写敏感：event_type 小写 stream_end 是普通事件帧", () => {
    const frame = parseSseLine('data: {"event_type": "stream_end"}');
    expect(frame.kind).toBe("event");
  });

  it("非 data 前缀行 → skip（注释/空行/杂行）", () => {
    expect(parseSseLine(": keep-alive").kind).toBe("skip");
    expect(parseSseLine("").kind).toBe("skip");
    expect(parseSseLine("event: custom").kind).toBe("skip");
    expect(parseSseLine("random text").kind).toBe("skip");
  });

  it("空 data 载荷 → skip", () => {
    expect(parseSseLine("data:").kind).toBe("skip");
    expect(parseSseLine("data: ").kind).toBe("skip");
  });

  it("非法 JSON → skip", () => {
    expect(parseSseLine("data: {not json").kind).toBe("skip");
  });

  it("数组 JSON → skip（事件帧必须是对象）", () => {
    expect(parseSseLine("data: [1, 2, 3]").kind).toBe("skip");
  });

  it("标量 JSON（数字/字符串/布尔/null）→ skip", () => {
    expect(parseSseLine("data: 42").kind).toBe("skip");
    expect(parseSseLine('data: "text"').kind).toBe("skip");
    expect(parseSseLine("data: true").kind).toBe("skip");
    expect(parseSseLine("data: null").kind).toBe("skip");
  });

  it("无空格前缀（data:{...}）与 CR 行尾容忍", () => {
    const frame = parseSseLine(
      'data:{"event_type": "A", "instance_id": "i1"}\r',
    );
    expect(frame.kind).toBe("event");
  });

  it("STREAM_END 常量值冻结", () => {
    expect(STREAM_END).toBe("STREAM_END");
  });
});
