# =============================================================================
# equivalence 命令（cli/commands/equivalence.py，c-series C3）
#
# 职责（roadmap_c3_equivalence_repro design §1/§4）：双运行时等价复现入口——
#   wfp equivalence --suite [--report PATH] [--json]
#       —— 13 检查套件（8 IN 对比 + E4 注入专项 + 4 N/A 边界；
#          需仓库检出 examples/，env WFP_EQUIVALENCE_EXAMPLES_ROOT 可覆盖）；
#   wfp equivalence <target.yaml> [--inputs JSON|@file] [--stub-output NODE_ID=JSON]...
#                   [--report PATH] [--json]
#       —— 单 YAML 双运行时对比（桩化：真实执行器 + agent/data_source 确定性
#          回显桩；--stub-output 逐节点定制；离线可跑、双引擎同桩同径）。
# exit code（沿 0/1/2 单一权威，design §1）：
#   0 = 全等价/套件全过（含预期边界例按声明处置——out_of_subset 非失败）；
#   1 = 存在非等价、langgraph 不可用（不伪造等价结论，DC-B4-03）、
#       参数缺失/互斥、校验失败或报告写入失败；
#   2 = 加载异常（文件缺失/解析失败/inputs 或 stub-output JSON 非法/examples 未定位）。
# 执行口径：单 asyncio.run 完成全部异步对比（沿 run_local.py 单环模式）；
#   命令装配（读文件/解析/校验）复用 cli/commands 共享装载层。
# =============================================================================

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from orchestration_platform.cli.commands import (
    WorkflowInvalidError,
    WorkflowLoadError,
    parse_workflow_text,
    read_workflow_file,
    validate_definition,
)
from orchestration_platform.cli.output import (
    EXIT_FAIL,
    EXIT_LOAD_ERROR,
    EXIT_OK,
    emit_error,
    emit_json,
    emit_text,
)
from orchestration_platform.domain.models.enums import Severity
from orchestration_platform.engine.equivalence import (
    VERDICT_NOT_EQUIVALENT,
    LangGraphUnavailableError,
    collect_env_info,
    compare_single_yaml,
    render_markdown,
    render_text_summary,
    resolve_examples_root,
    run_suite,
    to_json_payload,
)


def _parse_inputs(raw: Optional[str]) -> Dict[str, Any]:
    """--inputs 解析：JSON 字符串或 @file.json；缺省 {}（exit 2 口径校验）。"""
    if raw is None:
        return {}
    if raw.startswith("@"):
        path = Path(raw[1:])
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise WorkflowLoadError(f"inputs 文件读取失败：{path}：{error}") from error
        except json.JSONDecodeError as error:
            raise WorkflowLoadError(
                f"inputs 文件 JSON 解析失败：{path}：{error}"
            ) from error
    else:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise WorkflowLoadError(
                f"--inputs JSON 解析失败：{raw[:64]}：{error}"
            ) from error
    if not isinstance(payload, dict):
        raise WorkflowLoadError("--inputs 须为 JSON 对象 {...}（键值映射输入）")
    return payload


def _parse_stub_outputs(pairs: Optional[List[str]]) -> Dict[str, Any]:
    """--stub-output 解析（可重复 NODE_ID=JSON）：逐节点定制 agent/data_source 桩输出。"""
    stub_outputs: Dict[str, Any] = {}
    for pair in pairs or []:
        node_id, separator, payload = pair.partition("=")
        node_id = node_id.strip()
        if not separator or not node_id:
            raise WorkflowLoadError(
                f"--stub-output 格式须为 NODE_ID=<json>：{pair[:64]}"
            )
        try:
            stub_outputs[node_id] = json.loads(payload)
        except json.JSONDecodeError as error:
            raise WorkflowLoadError(
                f"--stub-output JSON 解析失败（{node_id}）：{error}"
            ) from error
    return stub_outputs


def _suite_loader(examples_root: Path):
    """套件范例装载器（example_file 相对路径 → WorkflowDefinition）。

    YAML 解析留在 CLI 层（引擎层不 import workflow 包，design §2 红线）；
    加载异常沿共享装载层语义向上传播（WorkflowLoadError → exit 2）。
    """

    def load_example(example_file: str):
        text = read_workflow_file(str(examples_root / example_file))
        return parse_workflow_text(text)

    return load_example


def _reconstruct_command(args) -> str:
    """重建人读命令串（报告环境信息用；--json 机器读不依赖此串）。"""
    parts = ["wfp", "equivalence"]
    if getattr(args, "suite", False):
        parts.append("--suite")
    if getattr(args, "target", None):
        parts.append(str(args.target))
    for key, flag in (("inputs", "--inputs"), ("report", "--report")):
        value = getattr(args, key, None)
        if value:
            parts.append(f"{flag} {value}")
    for pair in getattr(args, "stub_output", None) or []:
        parts.append(f"--stub-output {pair}")
    return " ".join(parts)


def _emit_result(args, result: Dict[str, Any], command: str) -> int:
    """三态输出 + 报告落盘 + exit code 判定（0/1 单一权威）。"""
    env = collect_env_info(command)
    json_mode = bool(getattr(args, "json", False))
    if json_mode:
        emit_json(to_json_payload(result, env))
    else:
        emit_text(render_text_summary(result, env))

    report_path = getattr(args, "report", None)
    if report_path:
        try:
            Path(report_path).write_text(
                render_markdown(result, env) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        except OSError as error:
            emit_error(f"报告写入失败：{report_path}：{error}")
            return EXIT_FAIL
        if not json_mode:
            emit_text(f"报告已写入：{report_path}")

    if result.get("mode") == "suite":
        return EXIT_OK if result.get("suite_pass") else EXIT_FAIL
    check = result.get("result", {})
    return EXIT_FAIL if check.get("verdict") == VERDICT_NOT_EQUIVALENT else EXIT_OK


def _run_suite_mode(args) -> int:
    """套件模式：resolve_examples_root → run_suite（13 检查）→ 三态输出。"""
    try:
        examples_root = resolve_examples_root()
    except FileNotFoundError as error:
        emit_error(str(error))
        return EXIT_LOAD_ERROR

    try:
        result = asyncio.run(run_suite(_suite_loader(examples_root)))
    except LangGraphUnavailableError as error:
        emit_error(str(error))
        return EXIT_FAIL
    except WorkflowLoadError as error:
        emit_error(str(error))
        return EXIT_LOAD_ERROR
    except WorkflowInvalidError as error:
        emit_error(f"套件范例定义无效：{error}")
        return EXIT_FAIL
    except Exception as error:  # noqa: BLE001 —— 基础设施异常如实报告不崩溃
        emit_error(f"套件执行失败：{error}")
        return EXIT_FAIL
    return _emit_result(args, result, _reconstruct_command(args))


def _run_single_mode(args, target: str) -> int:
    """单 YAML 模式：装载 + 校验 → 桩化双运行时对比 → 三态输出。"""
    # ① 解析（失败 → 2）
    try:
        text = read_workflow_file(target)
        definition = parse_workflow_text(text)
        inputs = _parse_inputs(getattr(args, "inputs", None))
        stub_outputs = _parse_stub_outputs(getattr(args, "stub_output", None))
    except WorkflowLoadError as error:
        emit_error(str(error))
        return EXIT_LOAD_ERROR
    except WorkflowInvalidError as error:
        emit_error(str(error))
        return EXIT_FAIL

    # ② 校验（ERROR 级问题 → 1，如实报告不执行——沿 run_local 口径）
    issues = validate_definition(definition)
    errors = [issue for issue in issues if issue.severity == Severity.ERROR]
    if errors:
        emit_error(f"工作流定义校验未通过（{len(errors)} 个 ERROR 级问题）：")
        for issue in errors:
            location = f"（节点 {issue.node_id}）" if issue.node_id else ""
            emit_error(f"  - [{issue.code}] {issue.message}{location}")
        return EXIT_FAIL

    # ③ 双运行时对比（单事件循环；出界按声明处置非失败）
    try:
        check = asyncio.run(compare_single_yaml(definition, inputs, stub_outputs))
    except LangGraphUnavailableError as error:
        emit_error(str(error))
        return EXIT_FAIL
    except Exception as error:  # noqa: BLE001 —— 引擎异常如实报告（exit 1）
        emit_error(f"对比执行失败：{error}")
        return EXIT_FAIL

    result = {
        "mode": "single",
        "definition_id": definition.definition_id,
        "result": check,
    }
    return _emit_result(args, result, _reconstruct_command(args))


def run_equivalence(args) -> int:
    """equivalence 命令入口：--suite 与 target 二选一分派。"""
    suite_mode = bool(getattr(args, "suite", False))
    target = getattr(args, "target", None)

    if suite_mode and target:
        emit_error("--suite 与 <target.yaml> 互斥：二选一")
        return EXIT_FAIL
    if not suite_mode and not target:
        emit_error(
            "缺少复现目标：wfp equivalence --suite（13 检查套件）或 "
            "wfp equivalence <工作流 YAML>（单 YAML 双运行时对比）"
        )
        help_parser = getattr(args, "equivalence_help_parser", None)
        if help_parser is not None:
            help_parser.print_help(file=sys.stderr)
        return EXIT_FAIL

    if suite_mode:
        return _run_suite_mode(args)
    return _run_single_mode(args, str(target))
