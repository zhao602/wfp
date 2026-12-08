# =============================================================================
# 等价对比 runner（engine/equivalence/runner.py，c-series C3）
#
# 职责：双运行时等价的结构化判定与聚合——
#   1. compare_case：IN 范例 E1 编译对比 / E2 序列+快照 / E3 终态（或错误码）/
#      E5 幂等 → CaseResult（布尔检查集 + verdict，不 assert——CLI 报告不崩溃）；
#   2. compare_e4_injection：E4 注入专项（双引擎错误码一致，同
#      NodeExecutionError 映射链）；
#   3. check_na_case：N/A 边界范例分类——硬边界经 _validate_subset 运行期
#      拒绝分类 OUT_OF_SUBSET_HARD；软边界静态归界标注 OUT_OF_SUBSET_SOFT
#      （DC-B4-02 裁决 3 口径不变）；
#   4. run_suite：13 检查聚合（8 IN + E4 注入 + 4 N/A）+ 套件通过判定
#      （verdict ∈ PASSING_VERDICTS——边界例按声明处置，不伪造等价，DC-B4-03）；
#   5. compare_single_yaml：单 YAML 桩化对比（回显桩 + 第二运行时
#      _validate_subset 预检出界分类；无第三参照源）。
# 纪律：
#   - 仅 import orchestration_platform.{domain,engine}（六前缀禁令 +
#     langgraph 隔离双合规；YAML 装载留在调用侧——测试/CLI 各自持有）；
#   - Scheduler(executor_registry=...) 无 settings、GraphCompiler() 裸构造
#     （与矩阵测试一致，不引 engine_wiring）；
#   - langgraph 不可用 → LangGraphUnavailableError（不伪造等价结论，DC-B4-03）；
#   - 矩阵测试语义母本：tests/integration/test_langgraph_equivalence_matrix.py
#     （13 断言行为零变化——本模块为该断言集的执行载体）。
# =============================================================================

from typing import Any, Callable, Dict, List, Optional

from orchestration_platform.domain.errors import (
    WF_VALIDATION_FAILED,
    DomainError,
    NodeExecutionError,
)
from orchestration_platform.domain.models.enums import InstanceStatus, NodeType
from orchestration_platform.domain.models.shared_state import SharedState
from orchestration_platform.engine.adapter.langgraph_adapter import (
    LangGraphAdapter,
    is_langgraph_available,
)
from orchestration_platform.engine.equivalence.cases import (
    E4_CASE_ID,
    E4_FAILING_NODE_ID,
    E4_INJECTED_CODE,
    IN_CASES,
    NA_CASES,
    EquivalenceCase,
    EquivalenceHarness,
)
from orchestration_platform.engine.graph_compiler import GraphCompiler
from orchestration_platform.engine.node_executor_registry import (
    NodeExecutorRegistry,
)
from orchestration_platform.engine.scheduler import Scheduler

# ---- verdict 常量（报告渲染与 JSON 载荷的单一权威） ----
VERDICT_EQUIVALENT = "equivalent"
VERDICT_NOT_EQUIVALENT = "not_equivalent"
VERDICT_OUT_OF_SUBSET_HARD = "out_of_subset_hard"
VERDICT_OUT_OF_SUBSET_SOFT = "out_of_subset_soft"

# 套件通过口径：等价 + 两类出界（边界例按声明处置）
PASSING_VERDICTS = frozenset(
    {
        VERDICT_EQUIVALENT,
        VERDICT_OUT_OF_SUBSET_HARD,
        VERDICT_OUT_OF_SUBSET_SOFT,
    }
)

# 范例装载器：example_file（相对 examples 根）→ WorkflowDefinition
# （YAML 解析留在调用侧——引擎层不 import workflow 包，design §2 红线）
ExampleLoader = Callable[[str], Any]


class LangGraphUnavailableError(RuntimeError):
    """langgraph 依赖不可用（不伪造等价结论，DC-B4-03）。"""


def _require_langgraph() -> None:
    """langgraph 依赖守卫：缺失即抛（CLI → exit 1；测试侧由 skipif 前置）。"""
    if not is_langgraph_available():
        raise LangGraphUnavailableError(
            "langgraph 依赖不可用，无法执行第二运行时（不伪造等价结论，DC-B4-03）"
        )


def _status_value(status: Any) -> Optional[str]:
    """InstanceStatus → 字符串值（报告/JSON 可序列化）。"""
    if status is None:
        return None
    return status.value if isinstance(status, InstanceStatus) else str(status)


def _engine_view(
    sequence: List[str],
    state_views: List[Dict[str, Any]],
    status: Optional[str],
    error_code: Optional[str],
    outputs: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """单引擎观察视图（结果载荷结构，报告/JSON 消费）。"""
    return {
        "sequence": list(sequence),
        "state_views": [dict(view) for view in state_views],
        "status": status,
        "error_code": error_code,
        "outputs": outputs,
    }


def _compiled_equal(compiled_lg: Any, compiled_builtin: Any) -> bool:
    """E1 编译产物对比（字段级相等 + 入口/节点序/终点集结构对账）。"""
    return (
        compiled_lg == compiled_builtin
        and compiled_lg.entry_node_id == compiled_builtin.entry_node_id
        and compiled_lg.node_order == compiled_builtin.node_order
        and compiled_lg.terminal_node_ids == compiled_builtin.terminal_node_ids
    )


def _build_result(
    *,
    check_id: str,
    case_id: str,
    kind: str,
    verdict: str,
    checks: Dict[str, bool],
    expected: Dict[str, Any],
    builtin: Optional[Dict[str, Any]],
    langgraph: Optional[Dict[str, Any]],
    boundary_reason: Optional[str],
    failure_detail: Optional[str] = None,
) -> Dict[str, Any]:
    """CaseResult 组装：verdict + 布尔检查集 + 双引擎观察 + 边界/失败说明。"""
    if failure_detail is None and verdict == VERDICT_NOT_EQUIVALENT:
        failed_checks = [name for name, ok in checks.items() if not ok]
        failure_detail = (
            "未通过检查：" + "、".join(failed_checks)
            if failed_checks
            else "对比异常（无检查记录）"
        )
    return {
        "check_id": check_id,
        "case_id": case_id,
        "kind": kind,
        "verdict": verdict,
        "checks": checks,
        "expected": expected,
        "builtin": builtin,
        "langgraph": langgraph,
        "boundary_reason": boundary_reason,
        "failure_detail": failure_detail,
    }


async def compare_case(definition: Any, case: EquivalenceCase) -> Dict[str, Any]:
    """IN 范例对比：E1 编译 / E2 序列+快照 / E3 终态（或错误码）/ E5 幂等。

    成功收敛用例：E3 = instance.outputs == final.node_outputs；
    确定性失败用例（expected_error_code 非 None）：E3 退化为错误码对比
    ——双引擎同码失败即等价（如 reflection_iteration 的 WF_LOOP_NOT_CONVERGED）。
    """
    _require_langgraph()
    harness = EquivalenceHarness(case.stub_outputs)

    # ---- 内置引擎（语义母本）----
    compiled_builtin, final_builtin, builtin_error = await harness.run_builtin(
        definition, case.inputs
    )
    builtin_sequence = list(harness.node_sequence)
    builtin_views = [dict(view) for view in harness.node_state_views]
    builtin_status = "failed" if builtin_error is not None else "succeeded"
    builtin_error_code = builtin_error.code if builtin_error is not None else None
    builtin_outputs = (
        dict(final_builtin.node_outputs) if final_builtin is not None else None
    )

    # ---- 第二运行时（LangGraph）----
    harness.reset_observations()
    compiled_lg, instance_lg = await harness.run_langgraph(definition, case.inputs)
    lg_sequence = list(harness.node_sequence)
    lg_views = [dict(view) for view in harness.node_state_views]

    # ---- E5 幂等：同输入重复执行 ----
    harness.reset_observations()
    _, instance_repeat = await harness.run_langgraph(definition, case.inputs)
    repeat_sequence = list(harness.node_sequence)

    checks: Dict[str, bool] = {
        "e1_compiled_equal": _compiled_equal(compiled_lg, compiled_builtin),
        "e2_builtin_expected_sequence": builtin_sequence == case.expected_sequence,
        "e2_sequence_equal": lg_sequence == builtin_sequence,
        "e2_state_views_equal": lg_views == builtin_views,
        "e2_langgraph_expected_sequence": lg_sequence == case.expected_sequence,
    }
    if case.expected_error_code is not None:
        # 确定性失败用例：双引擎同码失败即等价（E3 错误码对比）
        checks["e3_builtin_failed_expected"] = (
            builtin_error is not None
            and builtin_error.code == case.expected_error_code
            and final_builtin is None
        )
        checks["e3_langgraph_failed_expected"] = (
            instance_lg.status == InstanceStatus.FAILED
            and instance_lg.error is not None
            and instance_lg.error.get("code") == case.expected_error_code
        )
        checks["e3_error_code_equal"] = (
            checks["e3_builtin_failed_expected"]
            and checks["e3_langgraph_failed_expected"]
        )
        checks["e5_repeat_failed_equal"] = (
            instance_repeat.status == InstanceStatus.FAILED
            and instance_repeat.error is not None
            and instance_repeat.error.get("code") == case.expected_error_code
        )
    else:
        # 成功收敛用例：E3 终态 node_outputs 字段值对比
        checks["e3_builtin_succeeded"] = (
            builtin_error is None
            and final_builtin is not None
            and bool(final_builtin.node_outputs)
        )
        checks["e3_langgraph_succeeded"] = (
            instance_lg.status == InstanceStatus.SUCCEEDED
        )
        checks["e3_outputs_equal"] = (
            checks["e3_builtin_succeeded"]
            and checks["e3_langgraph_succeeded"]
            and instance_lg.outputs == final_builtin.node_outputs
        )
        checks["e5_repeat_outputs_equal"] = (
            instance_repeat.status == InstanceStatus.SUCCEEDED
            and instance_repeat.outputs == instance_lg.outputs
        )
    checks["e5_repeat_sequence_expected"] = repeat_sequence == case.expected_sequence

    return _build_result(
        check_id=case.case_id,
        case_id=case.case_id,
        kind="in",
        verdict=(
            VERDICT_EQUIVALENT if all(checks.values()) else VERDICT_NOT_EQUIVALENT
        ),
        checks=checks,
        expected={
            "sequence": list(case.expected_sequence),
            "error_code": case.expected_error_code,
        },
        builtin=_engine_view(
            builtin_sequence,
            builtin_views,
            builtin_status,
            builtin_error_code,
            builtin_outputs,
        ),
        langgraph=_engine_view(
            lg_sequence,
            lg_views,
            _status_value(instance_lg.status),
            instance_lg.error.get("code") if instance_lg.error else None,
            dict(instance_lg.outputs) if instance_lg.outputs is not None else None,
        ),
        boundary_reason=None,
    )


async def compare_e4_injection(
    definition: Any, case: EquivalenceCase
) -> Dict[str, Any]:
    """E4 注入专项：注入节点失败，双引擎错误码一致（同 NodeExecutionError 映射链）。"""
    _require_langgraph()
    harness = EquivalenceHarness(
        case.stub_outputs,
        failing_node_id=E4_FAILING_NODE_ID,
        injected_error_code=E4_INJECTED_CODE,
    )

    # 内置引擎：Scheduler.execute 抛 NodeExecutionError（同码回退链）
    compiled = await GraphCompiler().compile(definition)
    scheduler = Scheduler(executor_registry=harness.registry)
    initial = SharedState(
        instance_id="equivalence-e4-builtin",
        node_outputs=dict(case.inputs),
        current_node_id=compiled.entry_node_id,
    )
    builtin_error_code: Optional[str] = None
    builtin_raised = False
    try:
        await scheduler.execute(
            compiled, initial, "equivalence-e4-builtin", "equivalence-trace-e4"
        )
    except NodeExecutionError as error:
        builtin_raised = True
        builtin_error_code = error.code

    # 第二运行时：instance FAILED + 同错误码
    harness.reset_observations()
    compiled_lg, instance_lg = await harness.run_langgraph(definition, case.inputs)
    lg_sequence = list(harness.node_sequence)
    lg_views = [dict(view) for view in harness.node_state_views]

    checks: Dict[str, bool] = {
        "e1_compiled_equal": _compiled_equal(compiled_lg, compiled),
        "e4_builtin_raised": builtin_raised,
        "e4_builtin_code_injected": builtin_error_code == E4_INJECTED_CODE,
        "e4_langgraph_failed": (
            instance_lg.status == InstanceStatus.FAILED
            and instance_lg.error is not None
        ),
        "e4_langgraph_code_injected": (
            instance_lg.error is not None
            and instance_lg.error.get("code") == E4_INJECTED_CODE
        ),
    }

    return _build_result(
        check_id=f"{case.case_id} [E4 注入]",
        case_id=case.case_id,
        kind="e4",
        verdict=(
            VERDICT_EQUIVALENT if all(checks.values()) else VERDICT_NOT_EQUIVALENT
        ),
        checks=checks,
        expected={"error_code": E4_INJECTED_CODE},
        builtin=_engine_view(
            [], [], "failed" if builtin_raised else "succeeded", builtin_error_code, None
        ),
        langgraph=_engine_view(
            lg_sequence,
            lg_views,
            _status_value(instance_lg.status),
            instance_lg.error.get("code") if instance_lg.error else None,
            dict(instance_lg.outputs) if instance_lg.outputs is not None else None,
        ),
        boundary_reason=None,
    )


async def check_na_case(
    definition: Any, na_case: Dict[str, Any]
) -> Dict[str, Any]:
    """N/A 边界范例检查：硬边界运行期拒绝分类；软边界静态归界标注。

    - 硬边界预期 _validate_subset 抛 WF_VALIDATION_FAILED → OUT_OF_SUBSET_HARD；
      校验通过（边界漂移）或错误码异常 → NOT_EQUIVALENT（fail loud）；
    - 软边界（supervisor_routing）：CONTROL_FLOW 拓扑前置成立 →
      OUT_OF_SUBSET_SOFT（静态标注，不经矩阵执行，DC-B4-02 裁决 3）。
    """
    compiled = await GraphCompiler().compile(definition)
    if na_case["hard_boundary"]:
        adapter = LangGraphAdapter(executor_registry=NodeExecutorRegistry())
        rejected = False
        reject_code: Optional[str] = None
        try:
            adapter._validate_subset(compiled)
        except DomainError as error:
            rejected = True
            reject_code = error.code
        checks: Dict[str, bool] = {
            "na_subset_rejected": rejected,
            "na_reject_code_validation_failed": reject_code == WF_VALIDATION_FAILED,
        }
        if all(checks.values()):
            failure_detail = None
        elif not rejected:
            failure_detail = (
                "预期 _validate_subset 拒绝（硬边界），实际校验通过——"
                "子集边界文档可能过期，需复核 docs/langgraph-equivalence-matrix.md §0.2"
            )
        else:
            failure_detail = f"子集校验抛出非预期错误码：{reject_code}"
        return _build_result(
            check_id=str(na_case["case_id"]),
            case_id=str(na_case["case_id"]),
            kind="na_hard",
            verdict=(
                VERDICT_OUT_OF_SUBSET_HARD
                if all(checks.values())
                else VERDICT_NOT_EQUIVALENT
            ),
            checks=checks,
            expected={},
            builtin=None,
            langgraph=None,
            boundary_reason=str(na_case["reason"]),
            failure_detail=failure_detail,
        )

    # 软边界：supervisor_routing 静态归界（拓扑前置对照）
    node_types = {node.node_type for node in compiled.nodes}
    checks = {"na_supervisor_topology_control_flow": NodeType.CONTROL_FLOW in node_types}
    return _build_result(
        check_id=str(na_case["case_id"]),
        case_id=str(na_case["case_id"]),
        kind="na_soft",
        verdict=(
            VERDICT_OUT_OF_SUBSET_SOFT
            if checks["na_supervisor_topology_control_flow"]
            else VERDICT_NOT_EQUIVALENT
        ),
        checks=checks,
        expected={},
        builtin=None,
        langgraph=None,
        boundary_reason=str(na_case["reason"]),
        failure_detail=(
            None
            if checks["na_supervisor_topology_control_flow"]
            else "supervisor_routing 前置失守：编译产物无 CONTROL_FLOW 节点"
        ),
    )


async def _guard_check(
    check_id: str,
    case_id: str,
    kind: str,
    coro: Any,
) -> Dict[str, Any]:
    """单检查异常包裹（CLI 报告不崩溃）：意外异常 → NOT_EQUIVALENT + 详情。

    LangGraphUnavailableError 不包裹（整套件无法执行，向上传播供 CLI exit 1）。
    """
    try:
        return await coro
    except LangGraphUnavailableError:
        raise
    except Exception as error:  # noqa: BLE001 —— 报告不崩溃口径（design §2）
        return _build_result(
            check_id=check_id,
            case_id=case_id,
            kind=kind,
            verdict=VERDICT_NOT_EQUIVALENT,
            checks={},
            expected={},
            builtin=None,
            langgraph=None,
            boundary_reason=None,
            failure_detail=f"对比执行异常：{type(error).__name__}: {error}",
        )


async def run_suite(load_example: ExampleLoader) -> Dict[str, Any]:
    """13 检查套件：8 IN 对比 + E4 注入专项 + 4 N/A 边界分类 + 聚合判定。

    装载异常（文件缺失/解析失败）向上传播（CLI → exit 2）；
    langgraph 不可用 → LangGraphUnavailableError（CLI → exit 1）。
    """
    _require_langgraph()
    results: List[Dict[str, Any]] = []
    for case in IN_CASES:
        definition = load_example(case.example_file)
        results.append(
            await _guard_check(case.case_id, case.case_id, "in",
                               compare_case(definition, case))
        )
    e4_case = next(c for c in IN_CASES if c.case_id == E4_CASE_ID)
    results.append(
        await _guard_check(
            f"{e4_case.case_id} [E4 注入]",
            e4_case.case_id,
            "e4",
            compare_e4_injection(load_example(e4_case.example_file), e4_case),
        )
    )
    for na_case in NA_CASES:
        case_id = str(na_case["case_id"])
        results.append(
            await _guard_check(
                case_id,
                case_id,
                "na_hard" if na_case["hard_boundary"] else "na_soft",
                check_na_case(load_example(str(na_case["example_file"])), na_case),
            )
        )

    counts: Dict[str, int] = {
        VERDICT_EQUIVALENT: 0,
        VERDICT_NOT_EQUIVALENT: 0,
        VERDICT_OUT_OF_SUBSET_HARD: 0,
        VERDICT_OUT_OF_SUBSET_SOFT: 0,
    }
    for result in results:
        counts[result["verdict"]] += 1
    return {
        "mode": "suite",
        "results": results,
        "total": len(results),
        "counts": counts,
        "suite_pass": all(
            result["verdict"] in PASSING_VERDICTS for result in results
        ),
    }


async def compare_single_yaml(
    definition: Any,
    inputs: Dict[str, Any],
    stub_outputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """单 YAML 桩化对比（无第三参照源）。

    - 内置引擎：全能力执行（主运行时承载全部能力）；
    - 第二运行时：_validate_subset 预检——硬边界 → OUT_OF_SUBSET_HARD
      （不执行第二运行时，不伪造等价）；子集内 → E1/E2/E3 对比
      （E3 按双引擎实际终态动态分流：同成功比输出，同失败比错误码）；
    - 桩化：agent/data_source 确定性回显桩（未登记 node_id 回显
      {"echo_stub": true, "node_id": ...}），定制桩经 stub_outputs 传入
      （CLI --stub-output 逐节点覆盖）。
    """
    _require_langgraph()
    harness = EquivalenceHarness(stub_outputs or {}, echo_fallback=True)

    # ---- 内置引擎（全能力执行）----
    compiled_builtin, final_builtin, builtin_error = await harness.run_builtin(
        definition, inputs
    )
    builtin_sequence = list(harness.node_sequence)
    builtin_views = [dict(view) for view in harness.node_state_views]
    builtin_status = "failed" if builtin_error is not None else "succeeded"
    builtin_error_code = builtin_error.code if builtin_error is not None else None
    builtin_outputs = (
        dict(final_builtin.node_outputs) if final_builtin is not None else None
    )
    builtin_view = _engine_view(
        builtin_sequence,
        builtin_views,
        builtin_status,
        builtin_error_code,
        builtin_outputs,
    )

    # ---- 第二运行时子集预检（硬边界安全网；私有方法有意复用，先例口径） ----
    adapter = LangGraphAdapter(executor_registry=harness.registry)
    try:
        adapter._validate_subset(compiled_builtin)
    except DomainError as error:
        if error.code == WF_VALIDATION_FAILED:
            return _build_result(
                check_id=definition.definition_id,
                case_id=definition.definition_id,
                kind="single",
                verdict=VERDICT_OUT_OF_SUBSET_HARD,
                checks={"single_subset_preflight_rejected": True},
                expected={},
                builtin=builtin_view,
                langgraph=None,
                boundary_reason=str(error),
            )
        raise

    # ---- 第二运行时（子集内执行）----
    harness.reset_observations()
    compiled_lg, instance_lg = await harness.run_langgraph(definition, inputs)
    lg_sequence = list(harness.node_sequence)
    lg_views = [dict(view) for view in harness.node_state_views]

    checks: Dict[str, bool] = {
        "e1_compiled_equal": _compiled_equal(compiled_lg, compiled_builtin),
        "e2_sequence_equal": lg_sequence == builtin_sequence,
        "e2_state_views_equal": lg_views == builtin_views,
    }
    if builtin_error is None:
        # 双引擎成功收敛：E3 终态输出对比
        checks["e3_outputs_equal"] = (
            instance_lg.status == InstanceStatus.SUCCEEDED
            and instance_lg.outputs == final_builtin.node_outputs
        )
    else:
        # 双引擎失败态：E3 错误码对比（同码失败即等价）
        checks["e3_error_code_equal"] = (
            instance_lg.status == InstanceStatus.FAILED
            and instance_lg.error is not None
            and builtin_error.code == instance_lg.error.get("code")
        )

    return _build_result(
        check_id=definition.definition_id,
        case_id=definition.definition_id,
        kind="single",
        verdict=(
            VERDICT_EQUIVALENT if all(checks.values()) else VERDICT_NOT_EQUIVALENT
        ),
        checks=checks,
        expected={},
        builtin=builtin_view,
        langgraph=_engine_view(
            lg_sequence,
            lg_views,
            _status_value(instance_lg.status),
            instance_lg.error.get("code") if instance_lg.error else None,
            dict(instance_lg.outputs) if instance_lg.outputs is not None else None,
        ),
        boundary_reason=None,
    )
