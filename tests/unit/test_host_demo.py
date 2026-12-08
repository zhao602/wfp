# =============================================================================
# C2 宿主 Demo 单测（tests/unit/test_host_demo.py）
#
# 职责：examples/host-demo/app.py 行为锁定——登录/会话守卫、提交触发链、
#       SSE 帧格式；引擎交互经 FakeWorkflowClient 注入（零网络依赖）。
# 加载方式：importlib 按文件路径加载（examples/ 不在 pythonpath，亦不入包）。
# =============================================================================
import importlib.util
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from fastapi.testclient import TestClient
from wfp_sdk.models import (
    DefinitionSubmission,
    ExecutionEvent,
    InstanceInfo,
    InstanceResults,
)

_APP_PATH = (
    Path(__file__).resolve().parents[2] / "examples" / "host-demo" / "app.py"
)

_FAKE_EVENTS = [
    ExecutionEvent(
        event_id="e1",
        instance_id="inst-1",
        event_type="INSTANCE_STARTED",
        node_id="trigger_manual",
        timestamp="t1",
    ),
    ExecutionEvent(
        event_id="e2",
        instance_id="inst-1",
        event_type="NODE_COMPLETED",
        node_id="compute_answer",
        timestamp="t2",
    ),
]


def _load_app():
    spec = importlib.util.spec_from_file_location("host_demo_app_under_test", _APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeWorkflowClient:
    """镜像 wfp_sdk.WorkflowClient 使用面的假引擎客户端。"""

    def __init__(self, events: Optional[List[ExecutionEvent]] = None) -> None:
        self.events = list(events) if events else []
        self.calls: List[str] = []
        self.inputs: Dict[str, Any] = {}

    def __enter__(self) -> "FakeWorkflowClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        self.calls.append("close")

    def submit_definition(self, yaml_text: str) -> DefinitionSubmission:
        self.calls.append("submit_definition")
        assert "c2_host_demo_compute" in yaml_text
        return DefinitionSubmission(
            definition_id="c2_host_demo_compute", definition_version=1
        )

    def start_instance(
        self,
        definition_id: str,
        yaml_text: str,
        inputs: Optional[Dict[str, Any]] = None,
        business_category: Optional[str] = None,
    ) -> InstanceInfo:
        self.calls.append("start_instance")
        self.inputs = dict(inputs or {})
        return InstanceInfo(
            instance_id="inst-1",
            definition_id=definition_id,
            status="running",
            started_at="t0",
        )

    def get_instance(self, instance_id: str) -> InstanceInfo:
        self.calls.append("get_instance")
        return InstanceInfo(
            instance_id=instance_id,
            status="succeeded",
            started_at="t0",
            finished_at="t1",
        )

    def get_results(self, instance_id: str) -> InstanceResults:
        self.calls.append("get_results")
        return InstanceResults(
            instance_id=instance_id,
            status="succeeded",
            outputs={"answer": {"result": {"echo": "hello-c2", "doubled": 42}}},
            finished_at="t1",
        )

    def stream_events(self, instance_id: str) -> Iterator[ExecutionEvent]:
        self.calls.append("stream_events")
        yield from self.events


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _make_app_module():
    app_module = _load_app()
    app_module.SESSIONS.clear()
    return app_module


def _make_fake(app_module, monkeypatch):
    fake = FakeWorkflowClient(events=_FAKE_EVENTS)
    monkeypatch.setattr(app_module, "create_client", lambda: fake)
    return fake


def _make_logged_in_client(app_module) -> TestClient:
    client = TestClient(app_module.app)
    response = client.post(
        "/api/login", json={"username": "demo", "password": "demo123"}
    )
    assert response.status_code == 200
    return client


# ---------------------------------------------------------------------------
# 登录与会话守卫
# ---------------------------------------------------------------------------


class TestHostDemoAuth:
    def test_login_ok_sets_cookie(self):
        app_module = _make_app_module()
        client = TestClient(app_module.app)
        response = client.post(
            "/api/login", json={"username": "demo", "password": "demo123"}
        )
        assert response.status_code == 200
        assert response.json() == {"ok": True, "username": "demo"}
        assert "sid=" in response.headers.get("set-cookie", "")

    def test_login_bad_password_rejected(self):
        app_module = _make_app_module()
        client = TestClient(app_module.app)
        response = client.post(
            "/api/login", json={"username": "demo", "password": "wrong"}
        )
        assert response.status_code == 401

    def test_engine_endpoints_require_login(self):
        app_module = _make_app_module()
        client = TestClient(app_module.app)
        assert client.post("/api/run", json={"payload": "x", "base": 1}).status_code == 401
        assert client.get("/api/instances/inst-1").status_code == 401
        assert client.get("/api/instances/inst-1/results").status_code == 401
        assert (
            client.get("/api/instances/inst-1/events/stream").status_code == 401
        )

    def test_index_serves_html_without_login(self):
        app_module = _make_app_module()
        client = TestClient(app_module.app)
        response = client.get("/")
        assert response.status_code == 200
        assert "Acme 数据工坊" in response.text


# ---------------------------------------------------------------------------
# 引擎代理链（FakeWorkflowClient 注入）
# ---------------------------------------------------------------------------


class TestHostDemoEngineProxy:
    def test_run_submits_then_starts_with_inputs(self, monkeypatch):
        app_module = _make_app_module()
        fake = _make_fake(app_module, monkeypatch)
        client = _make_logged_in_client(app_module)
        response = client.post(
            "/api/run", json={"payload": "hello-c2", "base": 21}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["instance_id"] == "inst-1"
        assert body["definition_id"] == "c2_host_demo_compute"
        assert body["status"] == "running"
        # 提交先于触发；入参透传
        assert fake.calls[:2] == ["submit_definition", "start_instance"]
        assert fake.inputs == {"payload": "hello-c2", "base": 21.0}

    def test_instance_status_endpoint(self, monkeypatch):
        app_module = _make_app_module()
        _make_fake(app_module, monkeypatch)
        client = _make_logged_in_client(app_module)
        response = client.get("/api/instances/inst-1")
        assert response.status_code == 200
        body = response.json()
        assert body["instance_id"] == "inst-1"
        assert body["status"] == "succeeded"
        assert body["finished_at"] == "t1"

    def test_results_endpoint_returns_outputs(self, monkeypatch):
        app_module = _make_app_module()
        _make_fake(app_module, monkeypatch)
        client = _make_logged_in_client(app_module)
        response = client.get("/api/instances/inst-1/results")
        assert response.status_code == 200
        outputs = response.json()["outputs"]
        assert outputs["answer"]["result"]["doubled"] == 42
        assert outputs["answer"]["result"]["echo"] == "hello-c2"

    def test_sse_stream_frames_and_client_closed(self, monkeypatch):
        app_module = _make_app_module()
        fake = _make_fake(app_module, monkeypatch)
        client = _make_logged_in_client(app_module)
        response = client.get("/api/instances/inst-1/events/stream")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "event: INSTANCE_STARTED\ndata: " in response.text
        assert "event: NODE_COMPLETED\ndata: " in response.text
        # SSE 域：流消费完毕后客户端连接池必须关闭（finally 收尾）
        assert "close" in fake.calls

    def test_run_without_cookie_after_login_session_cleared(self, monkeypatch):
        app_module = _make_app_module()
        _make_fake(app_module, monkeypatch)
        client = _make_logged_in_client(app_module)
        app_module.SESSIONS.clear()  # 模拟服务重启（内存会话清空）
        response = client.post("/api/run", json={"payload": "x", "base": 1})
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# 内嵌演示工作流形状
# ---------------------------------------------------------------------------


class TestHostDemoYaml:
    def test_demo_yaml_shape(self):
        app_module = _make_app_module()
        yaml_text = app_module.DEMO_YAML
        assert 'definition_id: c2_host_demo_compute' in yaml_text
        assert "node_type: trigger" in yaml_text
        assert "node_type: code" in yaml_text
        assert 'spec_version: "1.0"' in yaml_text
        # 免 LLM：无任何模型/工具配置
        assert "llm" not in yaml_text.lower()
        assert "tool" not in yaml_text.lower()
