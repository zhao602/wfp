# =============================================================================
# 多副本订阅一致性验证 harness（scripts/verify_multi_replica.py，C6 T2）
#
# 职责：worker 模式拓扑（2026-12-09 用户裁决 ③）拉起 2 API 副本 + 1 worker
#       （共享 local_file 存储根与执行队列），验证：
#   - C1 跨副本订阅（两方向：trigger@B→subscribe@A / trigger@A→subscribe@B）
#   - C2 双订阅者事件流逐位一致（同实例 @A/@B 并行双流）
#   - C3 事件唯一且时间戳非降序（全部 4 条流）
#   - --smoke 模式：同拓扑运行 sdk-ts/e2e/smoke.mjs（两副本各一次）。
# 拓扑依据：in_process 下执行事件仅驻执行进程内存注册表，跨副本订阅不成立
#       （非代码缺陷）；worker 模式 worker 双写事件落账，任意副本读穿透可见
#       （docs/deploy.md §10）——证据见批次 design.md D5。
# 纪律：
#   1. 检查仅经 wfp_sdk 公开面驱动（零 import orchestration_platform）；
#   2. 复用 scripts/perf/_bench_common（定义构建/环境摘要）与 BenchServer
#      进程管理先例（进程组停机/日志落盘/healthz 轮询）；
#   3. 任何异常入 JSON（harness_error 节）退出 1——结果文件即排障入口。
# =============================================================================

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SDK_DIR = _REPO_ROOT / "sdk"
_PERF_DIR = _REPO_ROOT / "scripts" / "perf"

for _extra in (str(_SDK_DIR), str(_PERF_DIR)):
    if _extra not in sys.path:
        sys.path.insert(0, _extra)

from _bench_common import (  # noqa: E402
    bench_meta,
    build_pipeline_definition,
    definition_to_yaml,
    make_rows,
)
from wfp_sdk import WorkflowClient  # noqa: E402
from wfp_sdk.errors import WfpNotFoundError  # noqa: E402

RESULTS_DIR = (
    _REPO_ROOT / ".codeartsdoer" / "specs" / "roadmap_c6_embedding_ts" / "results"
)
DEFAULT_OUT = RESULTS_DIR / "multi_replica.json"
DEFAULT_SMOKE_OUT = RESULTS_DIR / "multi_replica_smoke.json"
_SERVER_MAIN = _REPO_ROOT / "scripts" / "perf" / "_server_main.py"
_SMOKE_MJS = _REPO_ROOT / "sdk-ts" / "e2e" / "smoke.mjs"

HEALTHZ_TIMEOUT_SECONDS = 60.0
WORKER_GRACE_SECONDS = 5.0
STOP_TIMEOUT_SECONDS = 20.0
CONSUME_TIMEOUT_SECONDS = 120.0
SUBSCRIBE_404_RETRY_SECONDS = 10.0
SMOKE_TIMEOUT_SECONDS = 300.0


# --------------------------------------------------------------- 子进程管理


class _ChildProcess:
    """受管子进程（BenchServer 先例：进程组停机 + 日志落盘 + 存活校验）。"""

    def __init__(
        self,
        name: str,
        cmd: List[str],
        env: Dict[str, str],
        cwd: str,
        log_path: Path,
    ) -> None:
        self.name = name
        self.cmd = cmd
        self.env = env
        self.cwd = cwd
        self.log_path = log_path
        self.proc: Optional[subprocess.Popen] = None
        self._log_fh = None

    def start(self) -> None:
        self._log_fh = open(self.log_path, "w", encoding="utf-8")
        popen_kwargs: Dict[str, Any] = {
            "env": self.env,
            "cwd": self.cwd,
            "stdout": self._log_fh,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True
        self.proc = subprocess.Popen(self.cmd, **popen_kwargs)

    @property
    def pid(self) -> Optional[int]:
        return self.proc.pid if self.proc is not None else None

    def raise_if_dead(self) -> None:
        if self.proc is not None and self.proc.poll() is not None:
            raise RuntimeError(
                f"{self.name} 进程提前退出（码 {self.proc.returncode}），"
                f"日志：{self.log_path}"
            )

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            if os.name == "nt":
                os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)
            else:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=STOP_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        if self._log_fh is not None:
            self._log_fh.close()
            self._log_fh = None


# --------------------------------------------------------------- 拓扑原语


def _assert_port_free(port: int) -> None:
    """起动前绑定探测（端口占用即失败——8320 系统保留先例）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError as exc:
        raise RuntimeError(
            f"端口 {port} 不可用（占用或系统保留；--port-a/--port-b 可换）"
        ) from exc
    finally:
        sock.close()


def _build_child_env(data_root: Path, queue_dir: Path) -> Dict[str, str]:
    """三子进程共享 env（真实环境变量 > .env，pydantic-settings 优先级）。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = (
        str(_REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    )
    env["STORAGE_BACKEND"] = "local_file"
    env["LOCAL_STORAGE_ROOT"] = str(data_root)
    env["EXECUTION_QUEUE_DIR"] = str(queue_dir)
    env["EXECUTION_MODE"] = "worker"
    return env


def _wait_healthz(port: int, child: _ChildProcess) -> None:
    deadline = time.monotonic() + HEALTHZ_TIMEOUT_SECONDS
    url = f"http://127.0.0.1:{port}/healthz"
    while time.monotonic() < deadline:
        child.raise_if_dead()
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise TimeoutError(
        f"API 副本（:{port}）{HEALTHZ_TIMEOUT_SECONDS}s 内未就绪，"
        f"日志：{child.log_path}"
    )


# --------------------------------------------------------------- 订阅原语


def _consume_events(client: WorkflowClient, instance_id: str) -> List[Dict[str, Any]]:
    """消费实例事件流至收尾（daemon 线程兜底防挂死；异常回抛主线程）。"""
    events: List[Dict[str, Any]] = []
    failure: List[BaseException] = []

    def _run() -> None:
        try:
            for event in client.stream_events(instance_id):
                events.append(
                    {
                        "event_id": event.event_id,
                        "event_type": event.event_type,
                        "node_id": event.node_id,
                        "timestamp": event.timestamp,
                    }
                )
        except BaseException as exc:  # noqa: BLE001 — 线程内异常收集后回抛
            failure.append(exc)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    thread.join(CONSUME_TIMEOUT_SECONDS)
    if thread.is_alive():
        raise TimeoutError(
            f"事件流消费超时（{CONSUME_TIMEOUT_SECONDS}s）：{instance_id}"
        )
    if failure:
        raise failure[0]
    return events


def _subscribe_with_retry(
    client: WorkflowClient, instance_id: str
) -> Tuple[List[Dict[str, Any]], int]:
    """订阅事件流；404（实例尚未可见）在窗口内重试。

    防御保留——worker 模式提交即同步落 INSTANCE_QUEUED
    （execution_runner.py:1216-1246），预期零重试。
    """
    deadline = time.monotonic() + SUBSCRIBE_404_RETRY_SECONDS
    retries = 0
    while True:
        try:
            return _consume_events(client, instance_id), retries
        except WfpNotFoundError:
            if time.monotonic() >= deadline:
                raise
            retries += 1
            time.sleep(0.2)


# --------------------------------------------------------------- C1/C2/C3


def _run_cross_direction(
    trigger_client: WorkflowClient,
    subscribe_client: WorkflowClient,
    definition_id: str,
    yaml_text: str,
    inputs: Dict[str, Any],
    trigger_label: str,
    subscribe_label: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """C1 单方向：trigger@X → subscribe@Y（跨副本读穿透全事件收口）。"""
    info = trigger_client.start_instance(definition_id, yaml_text, inputs=inputs)
    events, retries = _subscribe_with_retry(subscribe_client, info.instance_id)
    types = [event["event_type"] for event in events]
    checks = {
        "events_nonempty": len(events) > 0,
        "has_instance_started": "INSTANCE_STARTED" in types,
        "last_is_instance_completed": bool(types)
        and types[-1] == "INSTANCE_COMPLETED",
    }
    result: Dict[str, Any] = {
        "trigger": trigger_label,
        "subscribe": subscribe_label,
        "instance_id": info.instance_id,
        "event_count": len(events),
        "first_event_type": types[0] if types else None,
        "last_event_type": types[-1] if types else None,
        "subscribe_404_retries": retries,
        "event_types": types,
        "checks": checks,
        "status": "PASS" if all(checks.values()) else "FAIL",
    }
    return result, events


def _run_dual_subscriber(
    client_a: WorkflowClient,
    client_b: WorkflowClient,
    definition_id: str,
    yaml_text: str,
    inputs: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """C2：同实例双 SSE 流（@A/@B 并行）——event_id 序列逐位一致。"""
    info = client_a.start_instance(definition_id, yaml_text, inputs=inputs)
    outcome: Dict[str, Tuple[List[Dict[str, Any]], int]] = {}
    errors: Dict[str, BaseException] = {}

    def _subscribe(tag: str, client: WorkflowClient) -> None:
        try:
            outcome[tag] = _subscribe_with_retry(client, info.instance_id)
        except BaseException as exc:  # noqa: BLE001 — 线程异常回抛主线程
            errors[tag] = exc

    threads = [
        threading.Thread(
            target=_subscribe, args=("replica_a", client_a), daemon=True
        ),
        threading.Thread(
            target=_subscribe, args=("replica_b", client_b), daemon=True
        ),
    ]
    for thread in threads:
        thread.start()
    join_timeout = CONSUME_TIMEOUT_SECONDS + SUBSCRIBE_404_RETRY_SECONDS
    for thread in threads:
        thread.join(join_timeout)
    for tag, thread in zip(("replica_a", "replica_b"), threads):
        if thread.is_alive():
            errors[tag] = TimeoutError(f"双订阅者 {tag} 消费超时")
    if errors:
        detail = "; ".join(
            f"{tag}: {type(exc).__name__}: {exc}" for tag, exc in errors.items()
        )
        raise RuntimeError(f"双订阅者流失败：{detail}")

    events_a, retries_a = outcome["replica_a"]
    events_b, retries_b = outcome["replica_b"]
    ids_a = [event["event_id"] for event in events_a]
    ids_b = [event["event_id"] for event in events_b]
    types_a = [event["event_type"] for event in events_a]
    types_b = [event["event_type"] for event in events_b]
    checks = {
        "both_streams_nonempty": bool(events_a) and bool(events_b),
        "event_id_sequences_identical": ids_a == ids_b,
        "both_end_with_instance_completed": (
            bool(types_a)
            and types_a[-1] == "INSTANCE_COMPLETED"
            and bool(types_b)
            and types_b[-1] == "INSTANCE_COMPLETED"
        ),
    }
    result: Dict[str, Any] = {
        "trigger": "replica_a",
        "instance_id": info.instance_id,
        "streams": {
            "replica_a": {
                "event_count": len(events_a),
                "last_event_type": types_a[-1] if types_a else None,
                "subscribe_404_retries": retries_a,
                "event_types": types_a,
            },
            "replica_b": {
                "event_count": len(events_b),
                "last_event_type": types_b[-1] if types_b else None,
                "subscribe_404_retries": retries_b,
                "event_types": types_b,
            },
        },
        "checks": checks,
        "status": "PASS" if all(checks.values()) else "FAIL",
    }
    return result, events_a, events_b


def _check_stream_invariants(
    label: str, events: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """C3 单流：event_id 唯一 + timestamp 非降序（py3.10 不认 Z 后缀）。"""
    ids = [event["event_id"] for event in events]
    unique = len(ids) == len(set(ids))
    nondecreasing = True
    parse_error: Optional[str] = None
    try:
        stamps = [
            datetime.fromisoformat(str(event["timestamp"]).replace("Z", "+00:00"))
            for event in events
        ]
        nondecreasing = all(
            stamps[i] <= stamps[i + 1] for i in range(len(stamps) - 1)
        )
    except (TypeError, ValueError) as exc:
        parse_error = str(exc)
        nondecreasing = False
    checks = {
        "event_id_unique": unique,
        "timestamp_nondecreasing": nondecreasing,
    }
    return {
        "stream": label,
        "event_count": len(events),
        "checks": checks,
        "timestamp_parse_error": parse_error,
        "status": "PASS" if all(checks.values()) else "FAIL",
    }


def _run_checks(port_a: int, port_b: int) -> Dict[str, Any]:
    """C1×2 + C2 + C3（wfp_sdk 驱动；definition 复用 _bench_common 管道）。"""
    client_a = WorkflowClient(f"http://127.0.0.1:{port_a}")
    client_b = WorkflowClient(f"http://127.0.0.1:{port_b}")
    try:
        definition_id = f"wf_multi_replica_{int(time.time())}"
        definition = build_pipeline_definition(definition_id)
        yaml_text = definition_to_yaml(definition)
        inputs = {"raw_data": make_rows(120, with_nulls=True)}
        resolved = client_a.submit_definition(yaml_text).definition_id

        streams: Dict[str, List[Dict[str, Any]]] = {}
        results: Dict[str, Any] = {}

        c1_ba, events_ba = _run_cross_direction(
            client_b,
            client_a,
            resolved,
            yaml_text,
            inputs,
            trigger_label="replica_b",
            subscribe_label="replica_a",
        )
        results["c1_cross_direction_b_to_a"] = c1_ba
        streams["c1_b_to_a"] = events_ba
        print(
            f"[C1] trigger@replica_b -> subscribe@replica_a: {c1_ba['status']}"
            f"（events={c1_ba['event_count']}，"
            f"404_retries={c1_ba['subscribe_404_retries']}）"
        )

        c1_ab, events_ab = _run_cross_direction(
            client_a,
            client_b,
            resolved,
            yaml_text,
            inputs,
            trigger_label="replica_a",
            subscribe_label="replica_b",
        )
        results["c1_cross_direction_a_to_b"] = c1_ab
        streams["c1_a_to_b"] = events_ab
        print(
            f"[C1] trigger@replica_a -> subscribe@replica_b: {c1_ab['status']}"
            f"（events={c1_ab['event_count']}，"
            f"404_retries={c1_ab['subscribe_404_retries']}）"
        )

        c2, events_c2a, events_c2b = _run_dual_subscriber(
            client_a, client_b, resolved, yaml_text, inputs
        )
        results["c2_dual_subscriber"] = c2
        streams["c2_replica_a"] = events_c2a
        streams["c2_replica_b"] = events_c2b
        identical = c2["checks"]["event_id_sequences_identical"]
        print(
            f"[C2] dual subscriber @replica_a+@replica_b: {c2['status']}"
            f"（event_id 逐位一致={identical}）"
        )

        c3_streams = {
            label: _check_stream_invariants(label, events)
            for label, events in streams.items()
        }
        c3_checks = {
            "all_streams_event_id_unique": all(
                stream["checks"]["event_id_unique"]
                for stream in c3_streams.values()
            ),
            "all_streams_timestamp_nondecreasing": all(
                stream["checks"]["timestamp_nondecreasing"]
                for stream in c3_streams.values()
            ),
        }
        c3_status = (
            "PASS"
            if all(stream["status"] == "PASS" for stream in c3_streams.values())
            else "FAIL"
        )
        results["c3_stream_invariants"] = {
            "streams": c3_streams,
            "checks": c3_checks,
            "status": c3_status,
        }
        print(f"[C3] stream invariants（{len(c3_streams)} 条流）: {c3_status}")
        return results
    finally:
        client_a.close()
        client_b.close()


# --------------------------------------------------------------- smoke 模式


def _tail_lines(text: str, limit: int) -> List[str]:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-limit:]


def _run_smoke(port_a: int, port_b: int) -> Dict[str, Any]:
    """sdk-ts e2e smoke 对两副本各一次（TS 侧跨副本证据）。"""
    node_exe = shutil.which("node")
    if node_exe is None:
        raise RuntimeError("node 不在 PATH——无法运行 sdk-ts/e2e/smoke.mjs")
    if not _SMOKE_MJS.exists():
        raise RuntimeError(f"smoke 脚本缺失：{_SMOKE_MJS}")
    runs: Dict[str, Any] = {}
    for tag, port in (("replica_a", port_a), ("replica_b", port_b)):
        env = dict(os.environ)
        env["WFP_BASE_URL"] = f"http://127.0.0.1:{port}"
        proc = subprocess.run(
            [node_exe, str(_SMOKE_MJS)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=str(_REPO_ROOT),
            timeout=SMOKE_TIMEOUT_SECONDS,
        )
        runs[tag] = {
            "base_url": f"http://127.0.0.1:{port}",
            "exit_code": proc.returncode,
            "stdout_tail": _tail_lines(proc.stdout, 8),
            "stderr_tail": _tail_lines(proc.stderr, 8),
            "status": "PASS" if proc.returncode == 0 else "FAIL",
        }
        print(
            f"[SMOKE] {tag}（:{port}）: {runs[tag]['status']}"
            f"（exit={proc.returncode}）"
        )
    return {"node": node_exe, "runs": runs}


# --------------------------------------------------------------- 主流程


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="C6 T2 多副本订阅一致性验证（worker 模式拓扑，用户裁决 ③）"
    )
    parser.add_argument("--port-a", type=int, default=8331, help="API 副本 A 端口")
    parser.add_argument("--port-b", type=int, default=8332, help="API 副本 B 端口")
    parser.add_argument(
        "--out",
        default=None,
        help="JSON 输出路径（缺省 results/multi_replica[_smoke].json）",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="同拓扑拉起后运行 sdk-ts/e2e/smoke.mjs（两副本各一次）",
    )
    parser.add_argument(
        "--keep-temp", action="store_true", help="保留临时根（排障）"
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    out_path = (
        Path(args.out)
        if args.out
        else (DEFAULT_SMOKE_OUT if args.smoke else DEFAULT_OUT)
    )
    report: Dict[str, Any] = {
        "meta": {**bench_meta(), "mode": "worker", "smoke_mode": args.smoke},
    }
    children: List[_ChildProcess] = []
    temp_root: Optional[Path] = None
    harness_error: Optional[str] = None
    overall_pass = False
    try:
        temp_root = Path(tempfile.mkdtemp(prefix="wfp_multi_replica_"))
        port_a, port_b = args.port_a, args.port_b
        _assert_port_free(port_a)
        _assert_port_free(port_b)
        workdir = temp_root / "proc"
        data_root = temp_root / "data"
        queue_dir = temp_root / "execution_queue"
        workdir.mkdir(parents=True)
        data_root.mkdir(parents=True)
        env = _build_child_env(data_root, queue_dir)
        api_a = _ChildProcess(
            "api_a",
            [sys.executable, str(_SERVER_MAIN), "--port", str(port_a)],
            env,
            str(_REPO_ROOT),
            workdir / "api_a.log",
        )
        api_b = _ChildProcess(
            "api_b",
            [sys.executable, str(_SERVER_MAIN), "--port", str(port_b)],
            env,
            str(_REPO_ROOT),
            workdir / "api_b.log",
        )
        worker = _ChildProcess(
            "worker",
            [sys.executable, "-m", "orchestration_platform.worker"],
            env,
            str(_REPO_ROOT),
            workdir / "worker.log",
        )
        report["topology"] = {
            "mode": "worker",
            "ports": {"api_a": port_a, "api_b": port_b},
            "storage": {
                "backend": "local_file",
                "root": str(data_root),
                "queue_dir": str(queue_dir),
            },
            "env": {
                "EXECUTION_MODE": "worker",
                "STORAGE_BACKEND": "local_file",
                "EXECUTION_QUEUE_DIR": str(queue_dir),
                "LOCAL_STORAGE_ROOT": str(data_root),
            },
        }
        api_a.start()
        children.append(api_a)
        _wait_healthz(port_a, api_a)
        api_b.start()
        children.append(api_b)
        _wait_healthz(port_b, api_b)
        worker.start()
        children.append(worker)
        time.sleep(WORKER_GRACE_SECONDS)
        worker.raise_if_dead()
        report["topology"]["processes"] = {
            "api_a": api_a.pid,
            "api_b": api_b.pid,
            "worker": worker.pid,
        }
        if args.smoke:
            report["smoke"] = _run_smoke(port_a, port_b)
            overall_pass = all(
                run["status"] == "PASS"
                for run in report["smoke"]["runs"].values()
            )
        else:
            report["checks"] = _run_checks(port_a, port_b)
            overall_pass = all(
                check["status"] == "PASS" for check in report["checks"].values()
            )
        for child in children:
            child.raise_if_dead()
    except BaseException as exc:  # noqa: BLE001 — 异常入报告（排障入口）
        harness_error = f"{type(exc).__name__}: {exc}"
    finally:
        for child in children:
            child.stop()
        if temp_root is not None and not args.keep_temp:
            shutil.rmtree(temp_root, ignore_errors=True)

    if harness_error is not None:
        report["harness_error"] = harness_error
    report["overall"] = "PASS" if overall_pass else "FAIL"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print(
        f"[verify_multi_replica] mode=worker smoke={args.smoke}"
        f" ports={args.port_a}/{args.port_b}"
    )
    if harness_error is not None:
        print(f"[verify_multi_replica] harness_error: {harness_error}")
    print(f"[verify_multi_replica] overall={report['overall']} out={out_path}")
    if args.keep_temp and temp_root is not None:
        print(f"[verify_multi_replica] keep-temp: {temp_root}")
    return 0 if overall_pass else 1


if __name__ == "__main__":
    sys.exit(main())
