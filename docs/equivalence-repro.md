# 双运行时等价复现（wfp equivalence · c-series C3）

> 一条命令起双运行时，跑同一份 YAML，输出等价报告。「契约可移植」不再只是内部 13 例测试——任何人 clone 仓库后 30 秒可复现。
> 边界如实声明：复现范围 = 等价子集（顺序 / 条件分支（单层） / 单层循环）；子集外五项排除见 §5，防误读见 §6。

## 1. 30 秒复现（套件模式）

```bash
git clone <仓库地址> && cd <仓库目录>
pip install -e ".[test]"        # langgraph 随基础依赖安装（第二运行时）
wfp equivalence --suite         # 13 检查：8 IN 对比 + E4 注入专项 + 4 N/A 边界
```

- 套件需仓库检出（`examples/` 范例库）；根解析三层：env `WFP_EQUIVALENCE_EXAMPLES_ROOT` → `CWD/examples` → 自安装位置向上寻仓库。
- 实测输出（2026-12-08，langgraph 1.0.10，节选）：

```text
双运行时等价复现（wfp equivalence）
  wfp 0.3.1｜langgraph 1.0.10｜Python 3.10.20
  [EQUIVALENT（双运行时等价）] 1/13 sequential_pipeline
  ……（2~8 号检查同绿，略）
  [EQUIVALENT（双运行时等价）] 9/13 conditional_loop_pipeline [E4 注入]
  [OUT_OF_SUBSET（硬边界：子集校验拒绝）] 10/13 parallel_execution —— 排除①：并行扇出/汇聚（CONTROL_FLOW kind=parallel_join）
  [OUT_OF_SUBSET（硬边界：子集校验拒绝）] 11/13 subworkflow_nesting —— 排除⑤：子工作流嵌套（SUBWORKFLOW 节点）
  [OUT_OF_SUBSET（硬边界：子集校验拒绝）] 12/13 hierarchical_delegation —— 排除⑤：子工作流嵌套（SUBWORKFLOW 节点 ×2）
  [OUT_OF_SUBSET（软边界：静态归界标注）] 13/13 supervisor_routing —— 排除⑤：监督者动态路由模式（DC-B4-02 裁决 3 归界；拓扑为分支，语义为 agent 驱动监督者路由）
  汇总：13 检查，通过（等价 9｜出界-硬 3｜出界-软 1｜非等价 0）
  等价子集拓扑（三类）：顺序、条件分支（单层）、单层循环
  子集外排除（五项）：① 并行扇出/汇聚 ② HITL 挂起 ③ 回滚重放 ④ 多租户运行时 ⑤ 子工作流嵌套（含 SUPERVISOR 监督者子编排）
  防误读：子集外 ≠ 平台不支持——主运行时（内置引擎）承载全部能力，第二运行时（LangGraph 适配器）为等价子集
```

- 选项：`--report PATH`（Markdown 报告落盘，样例见 §4）/ `--json`（机器读载荷：结果 + 环境信息 + 边界声明结构化块）。

## 2. 单 YAML 复现（对比模式）

对任意一份工作流 YAML 起双运行时对比（无第三参照源，内置引擎为语义母本）：

```bash
wfp equivalence examples/sequential_pipeline/sequential_pipeline.yaml \
  --inputs '{"topic": "销售数据分析"}' \
  --stub-output 'read_data=[{"id": 1, "nickname": "u1"}]' \
  --stub-output 'analyze={"model_output": "分析结论"}' \
  --report report.md
```

- `--inputs`：JSON 字符串或 `@file.json`，缺省 `{}`（须为 JSON 对象）；
- `--stub-output NODE_ID=JSON`：可重复，逐节点定制 agent / data_source 桩输出；
- 未登记节点用确定性回显桩 `{"echo_stub": true, "node_id": ...}`——离线可跑、确定性、双引擎同桩同径；
- 子集外定义（并行 / 子工作流等）→ 第二运行时子集预检拒绝，报告标注 `OUT_OF_SUBSET` 与对应排除项，exit 0（边界按声明处置，非失败）。

**桩形状建议**：data_source → data_transform 链路建议给 **list 形状**桩（如上例 `read_data`——`handle_nulls` / `filter_rows` 等转换节点按行处理数据集），agent 节点给 dict 形状桩。

## 3. exit code（沿 0/1/2 单一权威，`cli/output.py`）

| 命令形态 | 0 | 1 | 2 |
| --- | --- | --- | --- |
| `--suite` | 套件全过（边界例按声明处置） | 存在非等价 / langgraph 不可用 / 报告写入失败 | 范例根未定位 / 范例加载异常 |
| `<target.yaml>` | 等价或 OUT_OF_SUBSET（边界按声明处置） | 非等价 / 校验失败 / langgraph 不可用 | 文件缺失 / 解析失败 / `--inputs`·`--stub-output` JSON 非法 |

langgraph 不可用时**不伪造等价结论**（DC-B4-03）：emit_error + exit 1，不输出任何等价性判定。

## 4. 报告样例（--report）

```markdown
# 双运行时等价复现报告（wfp equivalence）

## 环境信息
- 生成时间：2026-12-08T…（UTC）
- 复现命令：`wfp equivalence --suite`
- wfp 版本：0.3.1
- Python：3.10.20｜平台：Windows-…
- langgraph：1.0.10

## 等价子集与边界声明
**子集拓扑（三类）**：顺序、条件分支（单层）、单层循环
**子集外排除清单（五项，硬边界）**：（①~⑤ 逐项表）
**防误读**：子集外 ≠ 平台不支持——主运行时（内置引擎）承载全部能力，第二运行时（LangGraph 适配器）为等价子集

## 检查结果（13 检查 = 8 IN 对比 + E4 注入专项 + 4 N/A 边界）
（逐检查表：# / 检查 / 结论 / 边界·失败说明）

## 汇总
- 套件结论：通过（13 检查：等价 9｜出界-硬 3｜出界-软 1｜非等价 0）
```

三态渲染（markdown / stdout 文本 / JSON）边界声明**不缺省**——这是渲染契约而非文案建议，由 `tests/unit/test_equivalence_report.py` 守护：静默丢弃边界段即红。

## 5. 边界声明（与 `engine/equivalence/report.py` 同源文案）

- **等价子集拓扑（三类）**：顺序、条件分支（单层）、单层循环。
- **子集外排除清单（五项，硬边界）**：
  - ① **并行扇出/汇聚**——CONTROL_FLOW kind=parallel_join 等并行拓扑不映射；并行能力由主运行时（内置引擎）承载；
  - ② **HITL 挂起**——人工审核挂起/恢复链路不经第二运行时；
  - ③ **回滚重放**——rollback/replay 检查点恢复链路不经第二运行时；
  - ④ **多租户运行时**——租户级运行时隔离不在等价断言范围；
  - ⑤ **子工作流嵌套（含 SUPERVISOR 监督者子编排）**——SUBWORKFLOW 节点与 SUPERVISOR 动态派生子编排不在第二运行时映射范围。
- **防误读**：子集外 ≠ 平台不支持——主运行时（内置引擎）承载全部能力，第二运行时（LangGraph 适配器）为等价子集。

## 6. 防误读 FAQ

- **OUT_OF_SUBSET 是测试失败吗？** 不是。子集外范例按声明处置（报告标注对应排除项①~⑤），套件判定为通过；只有 NOT_EQUIVALENT（双运行时行为/错误码不一致）才是失败（exit 1）。
- **等价性到底在比什么？** E1 编译产物字段级相等 / E2 触发序列 + 逐节点状态快照 / E3 终态输出（失败态退化为错误码对比——同码失败即等价）/ E4 注入错误码一致 / E5 幂等。详见 [等价矩阵](langgraph-equivalence-matrix.md) §2。
- **回显桩（echo_stub）算不算作弊？** 桩化模式为「离线、确定性、双引擎同桩同径」而设计：trigger / control_flow / output_display / data_transform 为真实执行器（纯内存确定性），agent / data_source 为确定性桩——两引擎拿到**完全相同**的节点输出，对比的是运行时编排语义（调度、分支、循环、错误传播），不是节点内部实现。
- **langgraph 不可用怎么办？** 安装本包即含 `langgraph>=0.2`（基础依赖）；若人为禁用，命令如实报错 exit 1，不伪造等价结论。
- **在用户环境（不同 langgraph 版本）的结论？** 内部验证区间：langgraph 1.0.10 / 1.2.12 双版本 13/13；兼容区间 `langgraph>=0.2`（不使用 0.2 外高级 API——checkpointer / 子图零触碰）。用户环境复现结果以本命令实测输出为准。

## 7. 相关文档

- [等价矩阵与 E1~E5 口径](langgraph-equivalence-matrix.md)（§1 主表由 `scripts/generate_dual_runtime_matrix.py` 生成，勿手改）
- [双运行时边界与能力声明](dual-runtime-boundaries.md)（子集外方法级声明）
- [工作流定义 YAML 规范](yaml-spec.md)（五命令 CLI 节）
