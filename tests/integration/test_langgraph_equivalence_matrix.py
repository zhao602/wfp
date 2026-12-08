# =============================================================================
# LangGraph 等价矩阵（tests/integration/test_langgraph_equivalence_matrix.py）
#
# 覆盖验收：arch_review_gap_b4_architecture AC-B4-03（母 tasks 3.5，DC-05 裁决 2/3，
# design §4.6）：12 范例 × 双运行时矩阵——
#   E1 编译产物对比（CompiledWorkflow 字段级 + 结构对账）；
#   E2 触发序列 + 逐节点输出快照（双侧对齐）；
#   E3 终态 node_outputs 字段值对比；
#   E4 注入节点失败错误码对比；
#   E5 同输入重复执行输出一致（幂等）。
# 口径：
#   - 确定性依赖注入：双引擎共享同一执行器注册表实例（节点语义单源，INV-B4-01）；
#     真实执行器（trigger/control_flow/output_display/data_transform，确定性）+
#     确定性桩（agent/data_source，按 node_id 固定输出）；
#   - 8 套 IN 断言 E1~E5；4 套 N/A 静态标注排除原因（spec §0.2 预扫表）；
#   - langgraph 依赖不可用 → 全矩阵 skip 登记（不伪造等价结论，DC-B4-03）。
# C3 单源抽取（2026-12-08，roadmap_c3_equivalence_repro）：
#   - 13 例数据与确定性装置抽取为包资产 engine/equivalence/（本测试与
#     `wfp equivalence` CLI 共同消费，断言载体不变）；
#   - 本文件改薄断言层（判定逻辑在 engine/equivalence/runner.py，语义零变化）；
#   - 保留生成器锚点（scripts/generate_dual_runtime_matrix.py fail-loud 提取）：
#     ① 模块级 EXAMPLES_ROOT / MATRIX_IN / _NA_CASES 三名；
#     ② test_e4_error_code_parity 内 c.case_id == "conditional_loop_pipeline"
#       与 injected_code = "MATRIX_E4_INJECTED" 两行源码正则锚。
# =============================================================================

from pathlib import Path

import pytest

from orchestration_platform.engine.adapter.langgraph_adapter import (
    is_langgraph_available,
)
from orchestration_platform.engine.equivalence.cases import IN_CASES, NA_CASES
from orchestration_platform.engine.equivalence.runner import (
    VERDICT_EQUIVALENT,
    VERDICT_OUT_OF_SUBSET_HARD,
    VERDICT_OUT_OF_SUBSET_SOFT,
    check_na_case,
    compare_case,
    compare_e4_injection,
)
from orchestration_platform.workflow.yaml_workflow_parser import YamlWorkflowParser

EXAMPLES_ROOT = Path(__file__).resolve().parent.parent.parent / "examples"

# 生成器锚点（scripts/generate_dual_runtime_matrix.py 按模块属性读取：
# EXAMPLES_ROOT / MATRIX_IN / _NA_CASES——drift 即 --check fail-loud）
MATRIX_IN = IN_CASES
_NA_CASES = NA_CASES

requires_langgraph = pytest.mark.skipif(
    not is_langgraph_available(),
    reason="langgraph 依赖不可用：全矩阵 skip 登记（不伪造等价结论，DC-B4-03）",
)


def _parse_example(example_file: str):
    yaml_path = EXAMPLES_ROOT / example_file
    assert yaml_path.exists(), f"范例文件不存在: {yaml_path}"
    return YamlWorkflowParser().parse(yaml_path.read_text(encoding="utf-8"))


class TestLangGraphEquivalenceMatrix:
    """12 范例 × 双运行时等价矩阵（E1~E5）——薄断言层（C3 单源抽取）。"""

    @requires_langgraph
    @pytest.mark.asyncio
    @pytest.mark.parametrize("case", MATRIX_IN, ids=lambda c: c.case_id)
    async def test_in_examples_e1_to_e5(self, case):
        """8 套 IN 范例：E1 编译对比 / E2 序列+快照 / E3 终态（或错误码）/ E5 幂等。

        成功收敛用例：E3 = instance.outputs == final.node_outputs；
        确定性失败用例（expected_error_code 非 None）：E3 退化为错误码对比
        ——双引擎同码失败即等价（如 reflection_iteration 的 WF_LOOP_NOT_CONVERGED）。
        """
        definition = _parse_example(case.example_file)

        result = await compare_case(definition, case)

        assert result["verdict"] == VERDICT_EQUIVALENT, result["failure_detail"]
        assert all(result["checks"].values()), result["checks"]

    @requires_langgraph
    @pytest.mark.asyncio
    async def test_e4_error_code_parity(self):
        """E4：注入节点失败，双引擎错误码一致（同 NodeExecutionError 映射链）。"""
        case = next(c for c in MATRIX_IN if c.case_id == "conditional_loop_pipeline")
        injected_code = "MATRIX_E4_INJECTED"
        definition = _parse_example(case.example_file)

        result = await compare_e4_injection(definition, case)

        assert result["verdict"] == VERDICT_EQUIVALENT, result["failure_detail"]
        assert all(result["checks"].values()), result["checks"]
        assert result["builtin"]["error_code"] == injected_code
        assert result["langgraph"]["error_code"] == injected_code

    @pytest.mark.asyncio
    @pytest.mark.parametrize("na_case", _NA_CASES, ids=lambda c: c["case_id"])
    async def test_na_examples_out_of_subset(self, na_case):
        """4 套 N/A 范例：静态标注排除原因；硬边界项运行期子集校验拒绝。"""
        definition = _parse_example(na_case["example_file"])

        result = await check_na_case(definition, na_case)

        expected_verdict = (
            VERDICT_OUT_OF_SUBSET_HARD
            if na_case["hard_boundary"]
            else VERDICT_OUT_OF_SUBSET_SOFT
        )
        assert result["verdict"] == expected_verdict, result["failure_detail"]
        assert result["boundary_reason"] == na_case["reason"]
