# =============================================================================
# wfp equivalence 命令单测（tests/unit/test_cli_equivalence.py，c-series C3）
#
# 覆盖（roadmap_c3_equivalence_repro design §4/§7）：
#   - 骨架：--help 就绪（五命令 + equivalence 子帮助）、无目标帮助 + 1、
#     --suite 与 target 互斥 1；
#   - 单 YAML：等价例 exit 0（--inputs/--stub-output 定制桩）、
#     @file.json 输入、出界例 OUT_OF_SUBSET（硬边界）exit 0、
#     --report 落盘边界段、--json 载荷结构（boundary/env/result）、
#     加载异常 2（文件缺失/YAML 语法/inputs JSON 非法/stub-output 格式）、
#     校验失败 1（拓扑环路）、langgraph 不可用 1（不伪造等价结论，DC-B4-03）；
#   - 套件：--suite 13 检查 exit 0 + stdout 文本摘要（边界声明随行）、
#     --json + --report 组合（载荷结构 + 落盘边界段）。
#
# 约束：进程内 main(argv) 直调（沿 test_cli_validate 范式，§13.1）；
#       套件 examples 根经 WFP_EQUIVALENCE_EXAMPLES_ROOT 定点
#       （env 键 = engine/equivalence/cases.EXAMPLES_ROOT_ENV_KEY 单一权威，
#       不依赖 CWD）。
# =============================================================================

import json
from pathlib import Path

import pytest

from orchestration_platform.cli import main
from orchestration_platform.engine.equivalence import EXAMPLES_ROOT_ENV_KEY

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = _PROJECT_ROOT / "examples"
INVALID_FIXTURES = _PROJECT_ROOT / "tests" / "fixtures" / "invalid_workflow_definitions"

_SEQUENTIAL = EXAMPLES_DIR / "sequential_pipeline" / "sequential_pipeline.yaml"
_PARALLEL = EXAMPLES_DIR / "parallel_execution" / "parallel_execution.yaml"
_CYCLIC = INVALID_FIXTURES / "invalid_cyclic_connection.yaml"
_YAML_SYNTAX = INVALID_FIXTURES / "invalid_yaml_syntax_error.yaml"


@pytest.fixture
def examples_root_env(monkeypatch):
    """套件 examples 根定点（env 覆盖层；还原由 monkeypatch 保证）。"""
    monkeypatch.setenv(EXAMPLES_ROOT_ENV_KEY, str(EXAMPLES_DIR))
    yield


# =============================================================================
# ① 骨架（design §4：无参帮助 + 1、互斥 1）
# =============================================================================


class TestEquivalenceSkeleton:
    def test_help_lists_five_commands(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["--help"])
        assert exc_info.value.code == 0
        out = capsys.readouterr().out
        for token in ("validate", "diff", "graph", "run", "equivalence"):
            assert token in out

    def test_subcommand_help_ready(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["equivalence", "--help"])
        assert exc_info.value.code == 0
        out = capsys.readouterr().out
        assert "--suite" in out
        assert "--stub-output" in out
        assert "--report" in out

    def test_no_target_prints_help_and_fails(self, capsys):
        assert main(["equivalence"]) == 1
        captured = capsys.readouterr()
        assert "缺少复现目标" in captured.err
        assert "--suite" in captured.err  # 子命令帮助随行（stderr）

    def test_suite_and_target_mutex(self, capsys):
        assert main(["equivalence", "--suite", str(_SEQUENTIAL)]) == 1
        assert "互斥" in capsys.readouterr().err


# =============================================================================
# ② 单 YAML 模式（design §4：exit 0/1/2 三态 + 三渲染）
# =============================================================================


class TestEquivalenceSingleYaml:
    def test_sequential_equivalent_exit_zero(self, capsys):
        exit_code = main(
            [
                "equivalence",
                str(_SEQUENTIAL),
                "--inputs",
                '{"topic": "等价复现验证"}',
                "--stub-output",
                'read_data=[{"id": 1, "nickname": "u1"}]',
                "--stub-output",
                'analyze={"model_output": "分析结论"}',
            ]
        )
        assert exit_code == 0
        out = capsys.readouterr().out
        assert "EQUIVALENT（双运行时等价）" in out
        assert "sequential_pipeline" in out
        assert "内置引擎：succeeded" in out

    def test_inputs_at_file_json(self, capsys, tmp_path):
        inputs_file = tmp_path / "inputs.json"
        inputs_file.write_text('{"topic": "文件输入验证"}', encoding="utf-8")
        assert main(["equivalence", str(_SEQUENTIAL), "--inputs", f"@{inputs_file}"]) == 0

    def test_parallel_execution_out_of_subset_exit_zero(self, capsys):
        """出界例按声明处置非失败：OUT_OF_SUBSET（硬边界）→ exit 0。"""
        exit_code = main(["equivalence", str(_PARALLEL)])
        assert exit_code == 0
        out = capsys.readouterr().out
        assert "OUT_OF_SUBSET（硬边界：子集校验拒绝）" in out
        assert "排除①" in out
        assert "未执行（子集校验拒绝——硬边界，不伪造等价）" in out

    def test_report_written_with_boundary_section(self, capsys, tmp_path):
        report = tmp_path / "equivalence-report.md"
        exit_code = main(
            [
                "equivalence",
                str(_SEQUENTIAL),
                "--inputs",
                '{"topic": "报告落盘验证"}',
                "--report",
                str(report),
            ]
        )
        assert exit_code == 0
        out = capsys.readouterr().out
        assert f"报告已写入：{report}" in out
        text = report.read_text(encoding="utf-8")
        assert "双运行时等价复现报告（wfp equivalence）" in text
        assert "等价子集与边界声明" in text
        assert "①" in text and "⑤" in text
        assert "sequential_pipeline" in text

    def test_json_payload_structure(self, capsys):
        exit_code = main(
            [
                "equivalence",
                str(_SEQUENTIAL),
                "--inputs",
                '{"topic": "机器读验证"}',
                "--json",
            ]
        )
        assert exit_code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["mode"] == "single"
        assert payload["definition_id"] == "sequential_pipeline"
        assert payload["result"]["verdict"] == "equivalent"
        assert payload["result"]["checks"]["e1_compiled_equal"] is True
        assert len(payload["boundary"]["exclusions"]) == 5
        assert payload["boundary"]["anti_misread"]
        assert payload["env"]["wfp_version"]

    def test_missing_file_exit_two(self, capsys, tmp_path):
        assert main(["equivalence", str(tmp_path / "missing.yaml")]) == 2
        assert "文件读取失败" in capsys.readouterr().err

    def test_yaml_syntax_error_exit_two(self, capsys):
        assert main(["equivalence", str(_YAML_SYNTAX)]) == 2

    def test_invalid_inputs_json_exit_two(self, capsys):
        exit_code = main(["equivalence", str(_SEQUENTIAL), "--inputs", "{bad json"])
        assert exit_code == 2
        assert "--inputs JSON 解析失败" in capsys.readouterr().err

    def test_inputs_not_object_exit_two(self, capsys):
        assert main(["equivalence", str(_SEQUENTIAL), "--inputs", "[1, 2]"]) == 2

    def test_invalid_stub_output_format_exit_two(self, capsys):
        exit_code = main(["equivalence", str(_SEQUENTIAL), "--stub-output", "nojson"])
        assert exit_code == 2
        assert "NODE_ID=<json>" in capsys.readouterr().err

    def test_cyclic_validation_error_exit_one(self, capsys):
        """拓扑环路：解析通过、校验 ERROR → exit 1（沿 run_local 口径）。"""
        assert main(["equivalence", str(_CYCLIC)]) == 1
        assert "校验未通过" in capsys.readouterr().err

    def test_langgraph_unavailable_exit_one(self, capsys, monkeypatch):
        """langgraph 不可用 → exit 1（不伪造等价结论，DC-B4-03）。"""
        from orchestration_platform.engine.equivalence import runner as runner_module

        monkeypatch.setattr(runner_module, "is_langgraph_available", lambda: False)
        exit_code = main(["equivalence", str(_SEQUENTIAL)])
        assert exit_code == 1
        assert "langgraph 依赖不可用" in capsys.readouterr().err


# =============================================================================
# ③ 套件模式（design §4：--suite 13 检查 + 三渲染 + exit 映射）
# =============================================================================


class TestEquivalenceSuite:
    def test_suite_text_summary_exit_zero(self, capsys, examples_root_env):
        exit_code = main(["equivalence", "--suite"])
        assert exit_code == 0
        out = capsys.readouterr().out
        assert "双运行时等价复现（wfp equivalence）" in out
        assert "13 检查" in out
        assert "通过（等价 9｜出界-硬 3｜出界-软 1｜非等价 0）" in out
        assert "sequential_pipeline" in out
        assert "conditional_loop_pipeline [E4 注入]" in out
        # 边界声明随行（三渲染契约①②③）
        assert "等价子集拓扑（三类）" in out
        assert "子集外排除（五项）" in out
        assert "防误读：" in out

    def test_suite_json_and_report(self, capsys, tmp_path, examples_root_env):
        report = tmp_path / "suite-report.md"
        exit_code = main(
            ["equivalence", "--suite", "--json", "--report", str(report)]
        )
        assert exit_code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["mode"] == "suite"
        assert payload["suite_pass"] is True
        assert payload["total"] == 13
        assert payload["counts"]["equivalent"] == 9
        assert payload["counts"]["out_of_subset_hard"] == 3
        assert payload["counts"]["out_of_subset_soft"] == 1
        assert payload["counts"]["not_equivalent"] == 0
        assert len(payload["results"]) == 13
        assert payload["boundary"]["exclusions"][0]["id"] == "①"
        assert payload["env"]["wfp_version"]
        text = report.read_text(encoding="utf-8")
        assert "13 检查 = 8 IN 对比 + E4 注入专项 + 4 N/A 边界" in text
        for marker in ("①", "②", "③", "④", "⑤"):
            assert marker in text
        assert "套件结论：通过" in text

    def test_suite_missing_examples_root_exit_two(self, capsys, tmp_path, monkeypatch):
        monkeypatch.setenv(EXAMPLES_ROOT_ENV_KEY, str(tmp_path / "nowhere"))
        exit_code = main(["equivalence", "--suite"])
        assert exit_code == 2
        assert "指定的目录不存在" in capsys.readouterr().err
