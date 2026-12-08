# =============================================================================
# 等价套件包（engine/equivalence/，c-series C3）
#
# 职责：双运行时等价复现的包资产（13 例单源抽取）——
#   1. cases：13 例数据（IN_CASES 8 + NA_CASES 4 + E4 常量）+ 确定性装置
#      （EquivalenceHarness：双引擎共享注册表，INV-B4-01）+ examples 根解析；
#   2. runner：E1~E5 结构化判定（compare_case / compare_e4_injection /
#      check_na_case / compare_single_yaml）+ 13 检查套件聚合（run_suite）；
#   3. report：边界声明常量 + 三态渲染（markdown / 文本 / JSON）+ 环境信息。
# 消费方：tests/integration/test_langgraph_equivalence_matrix.py（薄断言层）
#      + cli/commands/equivalence.py（`wfp equivalence` 第 5 命令）。
# 纪律：本包仅 import orchestration_platform.{domain,engine}（六前缀禁令 +
#      langgraph 隔离双绿）；YAML 装载留在调用侧（引擎层不引 workflow 包）。
# =============================================================================

from orchestration_platform.engine.equivalence.cases import (
    E4_CASE_ID,
    E4_FAILING_NODE_ID,
    E4_INJECTED_CODE,
    EXAMPLES_ROOT_ENV_KEY,
    IN_CASES,
    NA_CASES,
    DeterministicStubExecutor,
    EquivalenceCase,
    EquivalenceHarness,
    RecordingExecutor,
    resolve_examples_root,
)
from orchestration_platform.engine.equivalence.report import (
    ANTI_MISREAD_SENTENCE,
    EXCLUSIONS,
    SUBSET_TOPOLOGIES,
    VERDICT_LABELS,
    boundary_block,
    collect_env_info,
    render_markdown,
    render_text_summary,
    to_json_payload,
)
from orchestration_platform.engine.equivalence.runner import (
    PASSING_VERDICTS,
    VERDICT_EQUIVALENT,
    VERDICT_NOT_EQUIVALENT,
    VERDICT_OUT_OF_SUBSET_HARD,
    VERDICT_OUT_OF_SUBSET_SOFT,
    LangGraphUnavailableError,
    check_na_case,
    compare_case,
    compare_e4_injection,
    compare_single_yaml,
    run_suite,
)

__all__ = [
    # cases（数据与确定性装置）
    "E4_CASE_ID",
    "E4_FAILING_NODE_ID",
    "E4_INJECTED_CODE",
    "EXAMPLES_ROOT_ENV_KEY",
    "IN_CASES",
    "NA_CASES",
    "DeterministicStubExecutor",
    "EquivalenceCase",
    "EquivalenceHarness",
    "RecordingExecutor",
    "resolve_examples_root",
    # runner（判定与聚合）
    "PASSING_VERDICTS",
    "VERDICT_EQUIVALENT",
    "VERDICT_NOT_EQUIVALENT",
    "VERDICT_OUT_OF_SUBSET_HARD",
    "VERDICT_OUT_OF_SUBSET_SOFT",
    "LangGraphUnavailableError",
    "check_na_case",
    "compare_case",
    "compare_e4_injection",
    "compare_single_yaml",
    "run_suite",
    # report（边界声明与渲染）
    "ANTI_MISREAD_SENTENCE",
    "EXCLUSIONS",
    "SUBSET_TOPOLOGIES",
    "VERDICT_LABELS",
    "boundary_block",
    "collect_env_info",
    "render_markdown",
    "render_text_summary",
    "to_json_payload",
]
