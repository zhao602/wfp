# =============================================================================
# 等价报告渲染（engine/equivalence/report.py，c-series C3）
#
# 职责：等价复现报告的三态渲染（markdown / stdout 文本 / JSON 载荷）——
#   1. 边界声明常量（与 docs/langgraph-equivalence-matrix.md §0 同源文案）：
#      三类子集拓扑 / 五项排除（①-⑤）/ 防误读句——风险栏缓解是渲染契约
#      而非文案建议（design §5），三渲染产物必含，静默丢弃边界段即红
#      （守护：tests/unit/test_equivalence_report.py）；
#   2. 环境信息采集（时间/命令/wfp 版本/Python/平台/langgraph 版本经
#      importlib.metadata 探测 + is_langgraph_available 守卫，不 import
#      langgraph）；
#   3. OUT_OF_SUBSET 结果行标注对应排除项（boundary_reason 承载）。
# 纪律：仅 import orchestration_platform.{domain,engine}；渲染纯函数零副作用
#      （落盘/打印由 CLI 层完成）。
# =============================================================================

import platform
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from typing import Any, Dict, List, Optional

from orchestration_platform import __version__
from orchestration_platform.engine.adapter.langgraph_adapter import (
    is_langgraph_available,
)
from orchestration_platform.engine.equivalence.runner import (
    VERDICT_EQUIVALENT,
    VERDICT_NOT_EQUIVALENT,
    VERDICT_OUT_OF_SUBSET_HARD,
    VERDICT_OUT_OF_SUBSET_SOFT,
)

# ---- 边界声明常量（docs/langgraph-equivalence-matrix.md §0 同源文案） ----

# 等价子集拓扑（三类，§0.1）
SUBSET_TOPOLOGIES: List[str] = ["顺序", "条件分支（单层）", "单层循环"]

# 子集外排除清单（五项，硬边界，§0.2）
EXCLUSIONS: List[Dict[str, str]] = [
    {
        "id": "①",
        "item": "并行扇出/汇聚",
        "detail": "CONTROL_FLOW kind=parallel_join 等并行拓扑不映射；并行能力由主运行时（内置引擎）承载",
    },
    {
        "id": "②",
        "item": "HITL 挂起",
        "detail": "人工审核挂起/恢复链路不经第二运行时",
    },
    {
        "id": "③",
        "item": "回滚重放",
        "detail": "rollback/replay 检查点恢复链路不经第二运行时",
    },
    {
        "id": "④",
        "item": "多租户运行时",
        "detail": "租户级运行时隔离不在等价断言范围",
    },
    {
        "id": "⑤",
        "item": "子工作流嵌套（含 SUPERVISOR 监督者子编排）",
        "detail": "SUBWORKFLOW 节点与 SUPERVISOR 动态派生子编排不在第二运行时映射范围",
    },
]

# 防误读句（design §5 契约③——子集外不等于不支持）
ANTI_MISREAD_SENTENCE = (
    "子集外 ≠ 平台不支持——主运行时（内置引擎）承载全部能力，"
    "第二运行时（LangGraph 适配器）为等价子集"
)

# verdict → 人读标签（报告行/汇总单一口径）
VERDICT_LABELS: Dict[str, str] = {
    VERDICT_EQUIVALENT: "EQUIVALENT（双运行时等价）",
    VERDICT_NOT_EQUIVALENT: "NOT_EQUIVALENT（双运行时不等价）",
    VERDICT_OUT_OF_SUBSET_HARD: "OUT_OF_SUBSET（硬边界：子集校验拒绝）",
    VERDICT_OUT_OF_SUBSET_SOFT: "OUT_OF_SUBSET（软边界：静态归界标注）",
}

_LANGGRAPH_PACKAGE = "langgraph"


def collect_env_info(command: str) -> Dict[str, Any]:
    """采集报告环境信息（契约④：时间/命令/工具版本/langgraph）。"""
    langgraph_available = is_langgraph_available()
    langgraph_version: Optional[str] = None
    if langgraph_available:
        try:
            langgraph_version = importlib_metadata.version(_LANGGRAPH_PACKAGE)
        except importlib_metadata.PackageNotFoundError:
            langgraph_version = None
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": command,
        "wfp_version": __version__,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "langgraph_available": langgraph_available,
        "langgraph_version": langgraph_version,
    }


def boundary_block() -> Dict[str, Any]:
    """边界声明结构化块（JSON 载荷内嵌，三渲染共源防漂移）。"""
    return {
        "subset_topologies": list(SUBSET_TOPOLOGIES),
        "exclusions": [dict(exclusion) for exclusion in EXCLUSIONS],
        "anti_misread": ANTI_MISREAD_SENTENCE,
    }


def to_json_payload(
    result: Dict[str, Any], env: Dict[str, Any]
) -> Dict[str, Any]:
    """机器可读载荷：结果 + 环境信息 + 边界声明（契约①-⑤不缺省）。"""
    payload: Dict[str, Any] = dict(result)
    payload["env"] = dict(env)
    payload["boundary"] = boundary_block()
    return payload


def _langgraph_desc(env: Dict[str, Any]) -> str:
    """langgraph 环境描述（版本号在位优先，缺失如实标注）。"""
    if env.get("langgraph_version"):
        return str(env["langgraph_version"])
    if env.get("langgraph_available"):
        return "在位（版本未知）"
    return "不可用"


def _check_note(check: Dict[str, Any]) -> str:
    """结果行说明列：出界标注排除项（契约⑤）；非等价给失败详情。"""
    return str(check.get("boundary_reason") or check.get("failure_detail") or "")


def _output_keys(engine_view: Optional[Dict[str, Any]]) -> str:
    """引擎观察视图 → 输出键摘要（终态 node_outputs 键序）。"""
    if not engine_view or not engine_view.get("outputs"):
        return "（无）"
    return "、".join(sorted(engine_view["outputs"].keys()))


def _boundary_markdown_lines() -> List[str]:
    """边界声明 Markdown 段（契约①②③）。"""
    lines: List[str] = [
        "## 等价子集与边界声明",
        "",
        f"**子集拓扑（三类）**：{'、'.join(SUBSET_TOPOLOGIES)}",
        "",
        "**子集外排除清单（五项，硬边界）**：",
        "",
        "| # | 排除项 | 说明 |",
        "| --- | --- | --- |",
    ]
    for exclusion in EXCLUSIONS:
        lines.append(
            f"| {exclusion['id']} | {exclusion['item']} | {exclusion['detail']} |"
        )
    lines.append("")
    lines.append(f"**防误读**：{ANTI_MISREAD_SENTENCE}")
    return lines


def _env_markdown_lines(env: Dict[str, Any]) -> List[str]:
    """环境信息 Markdown 段（契约④）。"""
    return [
        "## 环境信息",
        "",
        f"- 生成时间：{env.get('generated_at', '')}（UTC）",
        f"- 复现命令：`{env.get('command', '')}`",
        f"- wfp 版本：{env.get('wfp_version', '')}",
        f"- Python：{env.get('python_version', '')}｜平台：{env.get('platform', '')}",
        f"- langgraph：{_langgraph_desc(env)}",
    ]


def _suite_summary_line(result: Dict[str, Any]) -> str:
    """套件汇总行（通过判定 + 四类计数）。"""
    counts = result.get("counts", {})
    return (
        f"- 套件结论：{'通过' if result.get('suite_pass') else '未通过'}"
        f"（{result.get('total', 0)} 检查：等价 {counts.get(VERDICT_EQUIVALENT, 0)}｜"
        f"出界-硬 {counts.get(VERDICT_OUT_OF_SUBSET_HARD, 0)}｜"
        f"出界-软 {counts.get(VERDICT_OUT_OF_SUBSET_SOFT, 0)}｜"
        f"非等价 {counts.get(VERDICT_NOT_EQUIVALENT, 0)}）"
    )


def render_markdown(result: Dict[str, Any], env: Dict[str, Any]) -> str:
    """Markdown 报告（--report 落盘形态）：环境 + 边界声明 + 结果 + 汇总。"""
    lines: List[str] = ["# 双运行时等价复现报告（wfp equivalence）", ""]
    lines.extend(_env_markdown_lines(env))
    lines.append("")
    lines.extend(_boundary_markdown_lines())
    lines.append("")
    if result.get("mode") == "suite":
        lines.append("## 检查结果（13 检查 = 8 IN 对比 + E4 注入专项 + 4 N/A 边界）")
        lines.append("")
        lines.append("| # | 检查 | 结论 | 边界/失败说明 |")
        lines.append("| --- | --- | --- | --- |")
        for index, check in enumerate(result.get("results", []), start=1):
            lines.append(
                f"| {index} | `{check['check_id']}` "
                f"| {VERDICT_LABELS[check['verdict']]} | {_check_note(check)} |"
            )
        lines.append("")
        lines.append("## 汇总")
        lines.append("")
        lines.append(_suite_summary_line(result))
    else:
        check = result.get("result", {})
        lines.append("## 检查结果")
        lines.append("")
        lines.append(f"- 工作流：`{result.get('definition_id', '')}`")
        lines.append(f"- 结论：{VERDICT_LABELS[check.get('verdict', '')]}")
        note = _check_note(check)
        if note:
            lines.append(f"- 说明：{note}")
        builtin = check.get("builtin")
        if builtin:
            lines.append(
                f"- 内置引擎：{builtin.get('status')}（输出键：{_output_keys(builtin)}）"
            )
        langgraph = check.get("langgraph")
        if langgraph:
            lines.append(
                "- 第二运行时："
                f"{langgraph.get('status')}（输出键：{_output_keys(langgraph)}）"
            )
        elif check.get("verdict") == VERDICT_OUT_OF_SUBSET_HARD:
            lines.append("- 第二运行时：未执行（子集校验拒绝——硬边界，不伪造等价）")
    return "\n".join(lines)


def render_text_summary(result: Dict[str, Any], env: Dict[str, Any]) -> str:
    """stdout 文本摘要：环境 + 逐检查行 + 汇总 + 边界声明（契约内容不缺省）。"""
    lines: List[str] = ["双运行时等价复现（wfp equivalence）"]
    lines.append(
        f"  wfp {env.get('wfp_version', '')}｜langgraph {_langgraph_desc(env)}｜"
        f"Python {env.get('python_version', '')}"
    )
    if result.get("mode") == "suite":
        total = result.get("total", 0)
        for index, check in enumerate(result.get("results", []), start=1):
            note = _check_note(check)
            suffix = f" —— {note}" if note else ""
            lines.append(
                f"  [{VERDICT_LABELS[check['verdict']]}] "
                f"{index}/{total} {check['check_id']}{suffix}"
            )
        counts = result.get("counts", {})
        summary = (
            f"  汇总：{total} 检查，{'通过' if result.get('suite_pass') else '未通过'}"
            f"（等价 {counts.get(VERDICT_EQUIVALENT, 0)}｜"
            f"出界-硬 {counts.get(VERDICT_OUT_OF_SUBSET_HARD, 0)}｜"
            f"出界-软 {counts.get(VERDICT_OUT_OF_SUBSET_SOFT, 0)}｜"
            f"非等价 {counts.get(VERDICT_NOT_EQUIVALENT, 0)}）"
        )
        lines.append(summary)
    else:
        check = result.get("result", {})
        note = _check_note(check)
        suffix = f" —— {note}" if note else ""
        lines.append(
            f"  检查：{result.get('definition_id', '')} → "
            f"[{VERDICT_LABELS[check.get('verdict', '')]}]{suffix}"
        )
        builtin = check.get("builtin")
        if builtin:
            lines.append(
                f"  内置引擎：{builtin.get('status')}（输出键：{_output_keys(builtin)}）"
            )
        langgraph = check.get("langgraph")
        if langgraph:
            lines.append(
                "  第二运行时："
                f"{langgraph.get('status')}（输出键：{_output_keys(langgraph)}）"
            )
        elif check.get("verdict") == VERDICT_OUT_OF_SUBSET_HARD:
            lines.append("  第二运行时：未执行（子集校验拒绝——硬边界，不伪造等价）")
    # 边界声明（契约①②③——三渲染共源，不缺省）
    lines.append(f"  等价子集拓扑（三类）：{'、'.join(SUBSET_TOPOLOGIES)}")
    lines.append(
        "  子集外排除（五项）："
        + " ".join(f"{exclusion['id']} {exclusion['item']}" for exclusion in EXCLUSIONS)
    )
    lines.append(f"  防误读：{ANTI_MISREAD_SENTENCE}")
    return "\n".join(lines)
