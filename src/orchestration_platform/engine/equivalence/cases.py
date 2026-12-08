# =============================================================================
# 等价套件用例与确定性桩（engine/equivalence/cases.py，c-series C3）
#
# 职责：双运行时等价套件的用例数据与确定性执行装置——
#   1. 13 例单源：IN_CASES（8 套 IN 范例）+ NA_CASES（4 套 N/A 边界范例）
#      + E4 注入常量（原 tests/integration/test_langgraph_equivalence_matrix.py
#      内部定义，C3 抽取为包资产——测试与 `wfp equivalence` CLI 共同消费）；
#   2. 确定性装置：DeterministicStubExecutor（agent/data_source 按 node_id
#      固定输出，可选回显兜底）/ RecordingExecutor（触发序列与逐节点状态
#      视图捕获）/ EquivalenceHarness（双引擎共享同一执行器注册表实例，
#      INV-B4-01 节点语义单源）；
#   3. examples 根解析（resolve_examples_root 三层：env 覆盖 → CWD →
#      自本文件向上寻仓库，套件模式需仓库检出）。
# 纪律：
#   - 本模块仅 import orchestration_platform.{domain,engine}（engine 六前缀
#     import 禁令 + langgraph 隔离双合规；langgraph 经 adapter 公开面，
#     本模块零 langgraph 触点）；
#   - 数据与装置自矩阵测试原样搬移，语义零变化（矩阵 13/13 复绿为门禁）；
#   - E4 专项源码锚保留在矩阵测试内（生成器正则提取口径，
#     scripts/generate_dual_runtime_matrix.py fail-loud）。
# =============================================================================

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from orchestration_platform.domain.models.enums import NodeType, TriggerType
from orchestration_platform.domain.models.execution_instance import (
    StartInstanceRequest,
)
from orchestration_platform.domain.models.shared_state import SharedState
from orchestration_platform.domain.errors import DomainError
from orchestration_platform.engine.adapter.langgraph_adapter import LangGraphAdapter
from orchestration_platform.engine.graph_compiler import GraphCompiler
from orchestration_platform.engine.node_executor_registry import (
    NodeExecutorRegistry,
)
from orchestration_platform.engine.nodes.base import (
    NodeExecutionContext,
    NodeExecutionResult,
)
from orchestration_platform.engine.nodes.control_flow_node_executor import (
    ControlFlowNodeExecutor,
)
from orchestration_platform.engine.nodes.data_transform_node_executor import (
    DataTransformNodeExecutor,
)
from orchestration_platform.engine.nodes.output_display_node_executor import (
    OutputDisplayNodeExecutor,
)
from orchestration_platform.engine.nodes.trigger_node_executor import (
    TriggerNodeExecutor,
)
from orchestration_platform.engine.scheduler import Scheduler

# E4 注入专项常量（与矩阵测试源码锚同值——漂移时套件 E4 检查 fail-loud）：
#   - 专项用例 = conditional_loop_pipeline（错误传播链节点类型无关，
#     于该范例注入示范）；
#   - 注入错误码 = MATRIX_E4_INJECTED；
#   - 注入失败节点 = generate_draft。
E4_CASE_ID = "conditional_loop_pipeline"
E4_INJECTED_CODE = "MATRIX_E4_INJECTED"
E4_FAILING_NODE_ID = "generate_draft"

# examples 根解析环境覆盖键（套件模式需仓库内 examples/）
EXAMPLES_ROOT_ENV_KEY = "WFP_EQUIVALENCE_EXAMPLES_ROOT"


class EquivalenceCase:
    """IN 范例矩阵用例：确定性桩输出 + 预期触发序列（第三参照源）。

    expected_error_code 为 None 时预期成功收敛（E3 终态输出对比）；
    非 None 时预期确定性失败（E3 退化为错误码对比——等价性以双引擎
    同码失败证明，如 reflection_iteration 的 WF_LOOP_NOT_CONVERGED）。
    """

    def __init__(
        self,
        case_id: str,
        example_file: str,
        inputs: Dict[str, Any],
        stub_outputs: Dict[str, Any],
        expected_sequence: List[str],
        expected_error_code: Optional[str] = None,
    ) -> None:
        self.case_id = case_id
        self.example_file = example_file
        self.inputs = inputs
        self.stub_outputs = stub_outputs
        self.expected_sequence = expected_sequence
        self.expected_error_code = expected_error_code


# 8 套 IN 范例（矩阵 §0.2 预扫表，原样搬移）：
# - stub_outputs 按 node_id 给出 agent/data_source 确定性桩输出
#   （真实执行器为 trigger/control_flow/output_display/data_transform——纯内存确定性）；
# - expected_sequence 为推导的确定性路径（同时锚定内置引擎与第二运行时）。
IN_CASES: List[EquivalenceCase] = [
    EquivalenceCase(
        case_id="sequential_pipeline",
        example_file="sequential_pipeline/sequential_pipeline.yaml",
        inputs={"topic": "销售数据分析"},
        stub_outputs={
            # 数据集形状 = list（assemble_single_reference expected_kind="dataset"）
            "read_data": [{"id": 1, "nickname": "u1"}, {"id": 2, "nickname": "u2"}],
            "analyze": {"model_output": "分析结论：两条用户记录"},
        },
        expected_sequence=["trigger_start", "read_data", "analyze"],
    ),
    EquivalenceCase(
        case_id="conditional_loop_pipeline",
        example_file="conditional_loop_pipeline/conditional_loop_pipeline.yaml",
        inputs={"topic": "AI 平台评测", "target_score": 80},
        stub_outputs={
            "generate_draft": {"text": "draft-v0", "score": 0},
            "review_draft": {"text": "draft-final", "score": 100},
        },
        expected_sequence=[
            "trigger_start",
            "generate_draft",
            "review_loop",
            "review_draft",
            "branch_check",
            "review_loop",
            "display_result",
        ],
    ),
    EquivalenceCase(
        case_id="reflection_iteration",
        example_file="reflection_iteration/reflection_iteration.yaml",
        inputs={"task": "生成周报", "quality_threshold": "0.8"},
        stub_outputs={
            "generator_agent": {"content": "周报内容 v1", "version": 1},
            "critic_agent": {"score": 0.95, "feedback": "达标", "pass": True},
        },
        # 确定性失败用例：表达式引用 critique_result.pass——pass 为 Python
        # 关键字，ast.parse 必抛 SyntaxError → 求值器抛 DomainError →
        # 分支条件被跳过落默认、循环终止条件永不可满足 → 循环走满
        # max_iterations=5 后 WF_LOOP_NOT_CONVERGED（受限求值器下的真实
        # 确定性行为；等价性以双引擎同码失败证明）
        expected_sequence=(
            ["trigger_start"]
            + ["generator_agent", "critic_agent", "quality_check", "check_iterations"] * 6
        ),
        expected_error_code="WF_LOOP_NOT_CONVERGED",
    ),
    EquivalenceCase(
        case_id="drift_detection",
        example_file="drift_detection/drift_detection.yaml",
        inputs={"current_dataset_id": "cur-001", "baseline_dataset_id": "baseline-001"},
        # 受限求值器不支持 is not（IsNot 不在白名单）→ 条件求值抛错 →
        # _eval_branch 容错回落默认分支（baseline_missing_agent）——双引擎同径
        stub_outputs={
            # 数据集形状 = list（assemble_single_reference expected_kind="dataset"）
            "read_current_data": [{"feature_a": 1.0}, {"feature_a": 1.1}],
            "read_baseline_data": [{"feature_a": 0.8}],
            "drift_agent": {
                "baseline_established": True,
                "drift_detected": True,
                "drift_score": 0.5,
                "shifted_features": ["feature_a"],
                "notes": "确定性桩",
            },
            "baseline_missing_agent": {
                "baseline_established": False,
                "drift_detected": False,
                "drift_score": 0,
                "shifted_features": [],
                "notes": "基线未建立，本次不判定漂移",
            },
        },
        expected_sequence=[
            "trigger_start",
            "read_current_data",
            "baseline_check",
            "baseline_missing_agent",
            "display_result",
        ],
    ),
    EquivalenceCase(
        case_id="realtime_subscription_workflow",
        example_file="realtime_subscription/realtime_subscription_workflow.yaml",
        inputs={"event_data": {"order_id": "o-001"}, "event_type": "order_created"},
        stub_outputs={
            "classify_event": {"category": "order", "priority": "high", "requires_action": True},
            "process_high_priority": {"action_taken": "escalated", "result": "已升级处理", "alert_sent": True},
            "process_normal": {"action_taken": "processed", "result": "已常规处理"},
        },
        expected_sequence=[
            "trigger_on_event",
            "classify_event",
            "route_by_category",
            "process_high_priority",
            "display_result",
        ],
    ),
    EquivalenceCase(
        case_id="feature_engineering",
        example_file="feature_engineering/feature_engineering.yaml",
        inputs={"dataset_identifier": "ds-001", "feature_requirements": "按用户构造近 7 日行为统计特征"},
        stub_outputs={
            # 数据集形状 = list（assemble_single_reference expected_kind="dataset"）；
            # 第三行 user_id=None 供 handle_nulls(drop_row) 确定性剔除
            "read_upstream_data": [
                {"user_id": "u2", "active_days": 3},
                {"user_id": "u1", "active_days": 5},
                {"user_id": None, "active_days": 1},
            ],
            "feature_engineer_agent": {
                "feature_list": ["active_days"],
                "computed_features": ["active_days"],
                "pending_features": [],
                "notes": "确定性桩",
            },
        },
        expected_sequence=[
            "trigger_start",
            "read_upstream_data",
            "filter_invalid_records",
            "enrich_metadata",
            "feature_engineer_agent",
            "display_result",
        ],
    ),
    EquivalenceCase(
        case_id="data_engineering_agent",
        example_file="data_engineering/data_engineering_agent.yaml",
        inputs={"query_sql": "SELECT * FROM sales_records", "analysis_goal": "销售趋势分析"},
        stub_outputs={
            # 数据集形状 = list（assemble_single_reference expected_kind="dataset"）；
            # 第三行 order_id=None 供操作链首步 handle_nulls(drop_row) 确定性剔除
            "read_from_hologres": [
                {"order_id": "o1", "amount": 10, "region": "east", "product_category": "x"},
                {"order_id": "o2", "amount": 5, "region": "east", "product_category": "x"},
                {"order_id": None, "amount": 7, "region": "west", "product_category": "y"},
            ],
            "analysis_agent": {
                "trends": ["east 区域上升"],
                "anomalies": [],
                "insights": [],
                "recommendations": [],
            },
        },
        expected_sequence=[
            "trigger_start",
            "read_from_hologres",
            "clean_and_aggregate",
            "analysis_agent",
            "display_result",
        ],
    ),
    EquivalenceCase(
        case_id="data_transform_pipeline",
        example_file="data_transform_pipeline/data_transform_pipeline.yaml",
        inputs={},
        stub_outputs={
            # 数据集形状 = list（assemble_single_reference expected_kind="dataset"）；
            # 第三行 category=None 供 handle_nulls(drop_row) 确定性剔除
            "read_data": [
                {"id": 1, "category": "a", "value": 10},
                {"id": 2, "category": "a", "value": 5},
                {"id": 3, "category": None, "value": 7},
                {"id": 4, "category": "b", "value": 3},
            ],
        },
        expected_sequence=[
            "trigger_start",
            "read_data",
            "filter_data",
            "aggregate_data",
            "display_result",
        ],
    ),
]

# 4 套 N/A 范例（矩阵 §0.2 预扫表 + DC-B4-02，原样搬移）：
# - hard_boundary=True：运行期子集校验拒绝（_validate_subset 抛 WF_VALIDATION_FAILED）；
# - supervisor_routing：拓扑为条件分支，但语义为监督者动态路由模式，
#   按 DC-B4-02 裁决 3 归界排除⑤（静态标注，不经矩阵执行）。
NA_CASES = [
    {
        "case_id": "parallel_execution",
        "example_file": "parallel_execution/parallel_execution.yaml",
        "reason": "排除①：并行扇出/汇聚（CONTROL_FLOW kind=parallel_join）",
        "hard_boundary": True,
    },
    {
        "case_id": "subworkflow_nesting",
        "example_file": "subworkflow_nesting/subworkflow_nesting.yaml",
        "reason": "排除⑤：子工作流嵌套（SUBWORKFLOW 节点）",
        "hard_boundary": True,
    },
    {
        "case_id": "hierarchical_delegation",
        "example_file": "hierarchical_delegation/hierarchical_delegation.yaml",
        "reason": "排除⑤：子工作流嵌套（SUBWORKFLOW 节点 ×2）",
        "hard_boundary": True,
    },
    {
        "case_id": "supervisor_routing",
        "example_file": "supervisor_routing/supervisor_routing.yaml",
        "reason": "排除⑤：监督者动态路由模式（DC-B4-02 裁决 3 归界；拓扑为分支，语义为 agent 驱动监督者路由）",
        "hard_boundary": False,
    },
]


class DeterministicStubExecutor:
    """确定性桩执行器：按 node_id 返回固定输出（agent/data_source 注入用）。

    E4 注入口径：failing_node_id 命中时返回 success=False + 注入错误码
    （双引擎经同一 NodeExecutionError 映射链，错误码可比）。

    echo_fallback（单 YAML 模式）：node_id 未登记桩输出时返回确定性回显
    （{"echo_stub": true, "node_id": ...}）——离线可跑、双引擎同桩同径；
    关闭时（套件口径）行为与矩阵原桩逐字节一致（未登记返回 None）。
    """

    def __init__(
        self,
        node_type: NodeType,
        stub_outputs: Dict[str, Any],
        failing_node_id: Optional[str] = None,
        injected_error_code: Optional[str] = None,
        echo_fallback: bool = False,
    ) -> None:
        self._node_type = node_type
        self._stub_outputs = stub_outputs
        self._failing_node_id = failing_node_id
        self._injected_error_code = injected_error_code
        self._echo_fallback = echo_fallback

    @property
    def node_type(self) -> NodeType:
        return self._node_type

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        node_id = context.node_definition.node_id
        if node_id == self._failing_node_id:
            return NodeExecutionResult(
                success=False,
                error_code=self._injected_error_code or E4_INJECTED_CODE,
                error_message="E4 矩阵注入节点失败（确定性桩）",
            )
        output_value = self._stub_outputs.get(node_id)
        if output_value is None and self._echo_fallback:
            output_value = {"echo_stub": True, "node_id": node_id}
        return NodeExecutionResult(
            success=True,
            output_name=context.node_definition.output_name,
            output_value=output_value,
        )


class RecordingExecutor:
    """记录层执行器：捕获触发序列与逐节点状态视图（E2 断言数据源）。

    包装真实/桩执行器，不改其行为；双引擎共享同一注册表实例，
    故观察缓冲按引擎分段（reset_observations）。
    """

    def __init__(self, inner: Any, harness: "EquivalenceHarness") -> None:
        self._inner = inner
        self._harness = harness

    @property
    def node_type(self) -> NodeType:
        return self._inner.node_type

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        self._harness.node_sequence.append(context.node_definition.node_id)
        self._harness.node_state_views.append(
            dict(context.shared_state.node_outputs)
        )
        return await self._inner.execute(context)


class EquivalenceHarness:
    """确定性等价 harness（原矩阵 _MatrixHarness，C3 抽取复用）。

    双引擎共享同一执行器注册表实例（节点语义单源，INV-B4-01）：
    真实执行器（trigger/control_flow/output_display/data_transform——纯内存确定性）
    + 确定性桩（agent/data_source——按 node_id 固定输出）。
    """

    def __init__(
        self,
        stub_outputs: Dict[str, Any],
        failing_node_id: Optional[str] = None,
        injected_error_code: Optional[str] = None,
        echo_fallback: bool = False,
    ) -> None:
        self.node_sequence: List[str] = []
        self.node_state_views: List[Dict[str, Any]] = []
        self.registry = NodeExecutorRegistry()
        self.registry.register(self._recording(TriggerNodeExecutor()))
        self.registry.register(self._recording(ControlFlowNodeExecutor()))
        self.registry.register(self._recording(OutputDisplayNodeExecutor()))
        self.registry.register(self._recording(DataTransformNodeExecutor()))
        self.registry.register(
            self._recording(
                DeterministicStubExecutor(
                    NodeType.AGENT,
                    stub_outputs,
                    failing_node_id,
                    injected_error_code,
                    echo_fallback,
                )
            )
        )
        self.registry.register(
            self._recording(
                DeterministicStubExecutor(
                    NodeType.DATA_SOURCE,
                    stub_outputs,
                    failing_node_id,
                    injected_error_code,
                    echo_fallback,
                )
            )
        )

    def _recording(self, inner: Any) -> RecordingExecutor:
        return RecordingExecutor(inner, self)

    def reset_observations(self) -> None:
        """按引擎分段清空观察缓冲（注册表实例保持共享）。"""
        self.node_sequence.clear()
        self.node_state_views.clear()

    async def run_builtin(
        self,
        definition,
        inputs: Dict[str, Any],
        instance_id: str = "equivalence-builtin",
    ) -> tuple:
        """内置引擎链路：GraphCompiler → Scheduler（生产语义母本）。

        返回 (compiled, final_state, error)：error 非 None 时 final_state
        为 None（调度器抛出的 DomainError 原样捕获，供失败态错误码对比）。
        """
        compiled = await GraphCompiler().compile(definition)
        scheduler = Scheduler(executor_registry=self.registry)
        initial = SharedState(
            instance_id=instance_id,
            node_outputs=dict(inputs),
            current_node_id=compiled.entry_node_id,
        )
        try:
            final_state = await scheduler.execute(
                compiled, initial, instance_id, f"{instance_id}-trace"
            )
            return compiled, final_state, None
        except DomainError as error:
            return compiled, None, error

    async def run_langgraph(self, definition, inputs: Dict[str, Any]) -> tuple:
        """第二运行时链路：LangGraphAdapter（唯一 langgraph import 位）。"""
        adapter = LangGraphAdapter(executor_registry=self.registry)
        compiled = await adapter.compile(definition)
        instance = await adapter.start(
            StartInstanceRequest(
                definition_id=definition.definition_id,
                inputs=dict(inputs),
                trigger_type=TriggerType.MANUAL,
            )
        )
        return compiled, instance


def resolve_examples_root() -> Path:
    """解析套件范例根目录（三层：env 覆盖 → CWD → 自本文件向上寻仓库）。

    ① EXAMPLES_ROOT_ENV_KEY 指定（存在性校验，错误显式报告）；
    ② 当前工作目录下 examples/（仓库根运行）；
    ③ 自本模块文件向上逐级寻含 sequential_pipeline 范例的 examples/
       （src 布局 / editable 安装）。
    全部未命中 → FileNotFoundError（套件模式需仓库检出，CLI 映射 exit 2）。
    """
    env_value = os.environ.get(EXAMPLES_ROOT_ENV_KEY)
    if env_value:
        env_path = Path(env_value)
        if not env_path.is_dir():
            raise FileNotFoundError(
                f"{EXAMPLES_ROOT_ENV_KEY} 指定的目录不存在：{env_path}"
            )
        return env_path
    cwd_candidate = Path.cwd() / "examples"
    if _looks_like_examples_root(cwd_candidate):
        return cwd_candidate
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "examples"
        if _looks_like_examples_root(candidate):
            return candidate
    raise FileNotFoundError(
        "未定位到套件范例目录 examples/（套件模式需仓库检出："
        "克隆仓库后在仓库根运行，或设置 "
        f"{EXAMPLES_ROOT_ENV_KEY} 指向 examples/ 目录）"
    )


def _looks_like_examples_root(path: Path) -> bool:
    """examples 根识别锚：首套范例文件在位（防任意同名目录误判）。"""
    return (
        path / "sequential_pipeline" / "sequential_pipeline.yaml"
    ).is_file()
