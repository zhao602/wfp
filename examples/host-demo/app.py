#!/usr/bin/env python
# -*- coding: utf-8 -*-
# =============================================================================
# C2 宿主 Demo（examples/host-demo/app.py）
#
# 职责：c-series C2「宿主 Demo」——约 200 行假 SaaS：自有登录、自有界面，
#       引擎在背后（全部经 wfp_sdk.WorkflowClient，零平台 UI 依赖）。
# 架构：
#   浏览器 ──(cookie 会话)──> 本假 SaaS ──(wfp_sdk + 平台令牌)──> 编排引擎
#   宿主身份体系（内存用户表）与平台鉴权完全隔离；平台令牌只落宿主服务端 env。
# 免 LLM：演示工作流为 code 节点纯计算（平台需 CODE_NODE_ENABLED=true）。
# 用法：uvicorn app:app --port 8000（容器化见本目录 docker-compose.yml）。
# =============================================================================
import json
import os
import secrets
from pathlib import Path
from typing import Any, Dict, Iterator

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from wfp_sdk import WorkflowClient

# ---------------------------------------------------------------------------
# 配置（容器内经 env 注入；本地裸跑默认 127.0.0.1:8310）
# ---------------------------------------------------------------------------
WFP_BASE_URL = os.environ.get("WFP_BASE_URL", "http://127.0.0.1:8310")
WFP_TOKEN = os.environ.get("WFP_TOKEN") or None

_STATIC_DIR = Path(__file__).resolve().parent / "static"

# 假 SaaS 自有用户表与会话（内存态，重启即清——演示用途，非生产范式）
USERS: Dict[str, str] = {"demo": "demo123"}
SESSIONS: Dict[str, str] = {}

# ---------------------------------------------------------------------------
# 演示工作流（免 LLM：code 节点纯计算；形状同 sdk/demo/demo.py 已验证基线）
# ---------------------------------------------------------------------------
DEMO_YAML = """\
spec_version: "1.0"
definition_id: c2_host_demo_compute
name: C2 Host Demo Compute
definition_version: 1

inputs:
  - name: payload
    type: string
    required: true
    description: 文本载荷（宿主界面输入）
  - name: base
    type: number
    required: true
    description: 计算基数（宿主界面输入）

outputs:
  - name: answer
    type: object
    description: 计算结果（echo + doubled）

nodes:
  - node_id: trigger_manual
    name: Manual Trigger
    node_type: trigger
    configuration:
      trigger_type: manual

  - node_id: compute_answer
    name: Compute Answer
    node_type: code
    output_name: answer
    configuration:
      language: python
      code: |
        result = {"echo": params["payload"], "doubled": params["base"] * 2}

edges:
  - edge_id: e1
    source_node_id: trigger_manual
    target_node_id: compute_answer
"""

app = FastAPI(title="Acme 数据工坊（C2 宿主 Demo）", version="0.3.1")


# ---------------------------------------------------------------------------
# 请求体模型
# ---------------------------------------------------------------------------
class LoginBody(BaseModel):
    username: str
    password: str


class RunBody(BaseModel):
    payload: str
    base: float


# ---------------------------------------------------------------------------
# 内部
# ---------------------------------------------------------------------------
def create_client() -> WorkflowClient:
    """宿主 → 引擎客户端工厂（测试注入点：monkeypatch 本函数）。"""
    return WorkflowClient(WFP_BASE_URL, token=WFP_TOKEN)


def current_user(request: Request) -> str:
    """会话守卫：无有效 sid cookie 一律 401（宿主自有身份体系）。"""
    sid = request.cookies.get("sid")
    if not sid or sid not in SESSIONS:
        raise HTTPException(status_code=401, detail="未登录")
    return SESSIONS[sid]


# ---------------------------------------------------------------------------
# 宿主身份域（登录 / 首页）
# ---------------------------------------------------------------------------
@app.post("/api/login")
def login(body: LoginBody, response: Response) -> Dict[str, Any]:
    if USERS.get(body.username) != body.password:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    sid = secrets.token_urlsafe(24)
    SESSIONS[sid] = body.username
    response.set_cookie("sid", sid, httponly=True, samesite="lax")
    return {"ok": True, "username": body.username}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(_STATIC_DIR / "index.html")


# ---------------------------------------------------------------------------
# 引擎代理域（提交 / 触发 / 状态 / 事件 / 结果——全部经 wfp_sdk）
# ---------------------------------------------------------------------------
@app.post("/api/run")
def run(body: RunBody, user: str = Depends(current_user)) -> Dict[str, Any]:
    with create_client() as client:
        receipt = client.submit_definition(DEMO_YAML)
        info = client.start_instance(
            receipt.definition_id,
            DEMO_YAML,
            inputs={"payload": body.payload, "base": body.base},
        )
    return {
        "instance_id": info.instance_id,
        "definition_id": info.definition_id,
        "status": info.status,
        "started_at": info.started_at,
    }


@app.get("/api/instances/{instance_id}")
def instance_status(instance_id: str, user: str = Depends(current_user)) -> Dict[str, Any]:
    with create_client() as client:
        info = client.get_instance(instance_id)
    return {
        "instance_id": info.instance_id,
        "status": info.status,
        "started_at": info.started_at,
        "finished_at": info.finished_at,
    }


@app.get("/api/instances/{instance_id}/results")
def instance_results(instance_id: str, user: str = Depends(current_user)) -> Dict[str, Any]:
    with create_client() as client:
        results = client.get_results(instance_id)
    return {
        "instance_id": results.instance_id,
        "status": results.status,
        "outputs": results.outputs,
        "finished_at": results.finished_at,
    }


def _sse_frames(client: WorkflowClient, instance_id: str) -> Iterator[str]:
    """SDK SSE 事件 → 标准 text/event-stream 帧（event 名 = 事件类型）。"""
    try:
        for event in client.stream_events(instance_id):
            data = json.dumps(
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "node_id": event.node_id,
                    "timestamp": event.timestamp,
                    "payload": event.payload,
                },
                ensure_ascii=False,
            )
            yield f"event: {event.event_type}\ndata: {data}\n\n"
    finally:
        client.close()


@app.get("/api/instances/{instance_id}/events/stream")
def events_stream(instance_id: str, user: str = Depends(current_user)) -> StreamingResponse:
    return StreamingResponse(
        _sse_frames(create_client(), instance_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
