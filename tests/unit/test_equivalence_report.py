# =============================================================================
# 等价报告渲染守护（tests/unit/test_equivalence_report.py，c-series C3）
#
# 覆盖（roadmap_c3_equivalence_repro design §5 渲染契约①-⑤——风险栏缓解
# 是渲染契约而非文案建议，三渲染产物必含，静默丢弃边界段即红）：
#   - 契约①②③：三类子集拓扑 / 五项排除①-⑤ / 防误读句——markdown /
#     stdout 文本 / JSON 三渲染全量在位；
#   - 契约④：环境信息（时间/命令/工具版本/langgraph）三渲染在位；
#   - 契约⑤：OUT_OF_SUBSET 结果行标注对应排除项（boundary_reason 承载）；
#   - 渲染纯函数：输入载荷不被渲染过程变异（零副作用纪律）。
#
# 载荷：合成 CaseResult（结构 = engine/equivalence/runner._build_result），
#       不经引擎执行——契约守护与执行耗时解耦（快速反馈层）。
# =============================================================================

import copy

from orchestration_platform.engine.equivalence import (
    ANTI_MISREAD_SENTENCE,
    EXCLUSIONS,
    SUBSET_TOPOLOGIES,
    VERDICT_EQUIVALENT,
    VERDICT_NOT_EQUIVALENT,
    VERDICT_OUT_OF_SUBSET_HARD,
    VERDICT_OUT_OF_SUBSET_SOFT,
    collect_env_info,
    render_markdown,
    render_text_summary,
    to_json_payload,
)


def _env() -> dict:
    return collect_env_info("wfp equivalence --suite")


def _check(check_id, verdict, boundary_reason=None, failure_detail=None):
    """合成 CaseResult（结构对齐 runner._build_result 组装）。"""
    return {
        "check_id": check_id,
        "case_id": check_id,
        "kind": "in",
        "verdict": verdict,
        "checks": {},
        "expected": {},
        "builtin": None,
        "langgraph": None,
        "boundary_reason": boundary_reason,
        "failure_detail": failure_detail,
    }


def _suite_result() -> dict:
    """合成套件载荷：四类 verdict 各一（含出界硬/软 + 非等价行标注）。"""
    results = [
        _check("sequential_pipeline", VERDICT_EQUIVALENT),
        _check(
            "parallel_execution",
            VERDICT_OUT_OF_SUBSET_HARD,
            boundary_reason="排除①：并行扇出/汇聚（CONTROL_FLOW kind=parallel_join）",
        ),
        _check(
            "supervisor_routing",
            VERDICT_OUT_OF_SUBSET_SOFT,
            boundary_reason="排除⑤：监督者动态路由模式（软边界：静态归界标注）",
        ),
        _check(
            "regression_probe",
            VERDICT_NOT_EQUIVALENT,
            failure_detail="未通过检查：e2_sequence_equal",
        ),
    ]
    return {
        "mode": "suite",
        "results": results,
        "total": len(results),
        "counts": {
            "equivalent": 1,
            "not_equivalent": 1,
            "out_of_subset_hard": 1,
            "out_of_subset_soft": 1,
        },
        "suite_pass": False,
    }


def _engine_view_payload():
    return {
        "sequence": ["trigger_start", "analyze"],
        "state_views": [],
        "status": "succeeded",
        "error_code": None,
        "outputs": {"report": {"k": 1}},
    }


# =============================================================================
# ① 边界声明常量形状（契约①②③单一权威）
# =============================================================================


class TestBoundaryConstants:
    def test_exclusions_five_items_numbered(self):
        assert [item["id"] for item in EXCLUSIONS] == ["①", "②", "③", "④", "⑤"]
        for item in EXCLUSIONS:
            assert item["item"]
            assert item["detail"]

    def test_subset_topologies_three(self):
        assert len(SUBSET_TOPOLOGIES) == 3
        assert SUBSET_TOPOLOGIES[0] == "顺序"
        assert "单层循环" in SUBSET_TOPOLOGIES


# =============================================================================
# ② 三渲染契约（design §5：产物必含，静默丢弃即红）
# =============================================================================


class TestRenderContract:
    def test_markdown_contains_full_boundary_declaration(self):
        """契约①②③：markdown 五项排除逐项 + 三拓扑 + 防误读句。"""
        text = render_markdown(_suite_result(), _env())
        for exclusion in EXCLUSIONS:
            assert exclusion["id"] in text
            assert exclusion["item"] in text
            assert exclusion["detail"] in text
        for topology in SUBSET_TOPOLOGIES:
            assert topology in text
        assert ANTI_MISREAD_SENTENCE in text

    def test_markdown_contains_env_info(self):
        """契约④：环境信息段（时间/命令/版本/平台/langgraph）。"""
        text = render_markdown(_suite_result(), _env())
        assert "## 环境信息" in text
        assert "复现命令：`wfp equivalence --suite`" in text
        assert "wfp 版本" in text
        assert "langgraph" in text

    def test_markdown_out_of_subset_rows_carry_boundary_reason(self):
        """契约⑤：出界行标注对应排除项（硬①/软⑤）。"""
        text = render_markdown(_suite_result(), _env())
        assert "排除①：并行扇出/汇聚" in text
        assert "排除⑤：监督者动态路由" in text

    def test_text_summary_contains_full_boundary_declaration(self):
        """契约①②③：stdout 文本摘要边界段不缺省。"""
        text = render_text_summary(_suite_result(), _env())
        for exclusion in EXCLUSIONS:
            assert exclusion["id"] in text
            assert exclusion["item"] in text
        for topology in SUBSET_TOPOLOGIES:
            assert topology in text
        assert ANTI_MISREAD_SENTENCE in text

    def test_text_summary_suite_lines(self):
        """套件文本行：逐检查 verdict 标签 + 汇总四类计数。"""
        text = render_text_summary(_suite_result(), _env())
        assert "汇总：4 检查，未通过" in text
        assert "（等价 1｜出界-硬 1｜出界-软 1｜非等价 1）" in text
        assert "EQUIVALENT（双运行时等价）" in text
        assert "NOT_EQUIVALENT（双运行时不等价）" in text

    def test_json_payload_boundary_block_complete(self):
        """契约①②③：JSON 载荷 boundary 块全量（结构化共源）。"""
        payload = to_json_payload(_suite_result(), _env())
        assert payload["boundary"]["subset_topologies"] == SUBSET_TOPOLOGIES
        assert payload["boundary"]["exclusions"] == EXCLUSIONS
        assert payload["boundary"]["anti_misread"] == ANTI_MISREAD_SENTENCE

    def test_json_payload_env_and_results(self):
        """契约④⑤：JSON 载荷 env 块 + 出界结果行标注。"""
        payload = to_json_payload(_suite_result(), _env())
        assert payload["env"]["command"] == "wfp equivalence --suite"
        assert payload["env"]["wfp_version"]
        assert payload["env"]["langgraph_available"] in (True, False)
        assert payload["total"] == 4
        hard = [
            item
            for item in payload["results"]
            if item["verdict"] == VERDICT_OUT_OF_SUBSET_HARD
        ]
        assert hard and "排除①" in hard[0]["boundary_reason"]


# =============================================================================
# ③ 单 YAML 模式渲染（--report / stdout 摘要分支）
# =============================================================================


class TestSingleModeRender:
    def _single_result(self, verdict=VERDICT_OUT_OF_SUBSET_HARD, boundary_reason=None):
        check = _check("probe_workflow", verdict, boundary_reason=boundary_reason)
        check["builtin"] = _engine_view_payload()
        return {"mode": "single", "definition_id": "probe_workflow", "result": check}

    def test_single_out_of_subset_markdown(self):
        result = self._single_result(
            boundary_reason="排除②：HITL 挂起（人工审核链路）"
        )
        text = render_markdown(result, _env())
        assert "probe_workflow" in text
        assert "排除②：HITL 挂起" in text
        assert "未执行（子集校验拒绝——硬边界，不伪造等价）" in text

    def test_single_equivalent_text_summary(self):
        result = self._single_result(verdict=VERDICT_EQUIVALENT)
        result["result"]["langgraph"] = _engine_view_payload()
        text = render_text_summary(result, _env())
        assert "EQUIVALENT（双运行时等价）" in text
        assert "内置引擎：succeeded" in text
        assert "第二运行时：succeeded" in text


# =============================================================================
# ④ 渲染纯函数（输入载荷零变异）
# =============================================================================


class TestRenderPurity:
    def test_renders_do_not_mutate_payload(self):
        result = _suite_result()
        env = _env()
        snapshot = copy.deepcopy(result)
        render_markdown(result, env)
        render_text_summary(result, env)
        to_json_payload(result, env)
        assert result == snapshot
