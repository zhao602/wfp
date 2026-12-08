# 性能基准（c-series C5）

> 四基准单机全栈实测（真实 uvicorn 服务 + `wfp_sdk` 公共客户端），两遍法口径
> （计时遍 / 内存遍分离），脚本入仓、命令公开、硬件如实标注——任何人 clone 后
> 可复现本页数字。当前数字实测于 HEAD `638d137`（2026-12-08）。
> 数字用于对照与容量级参考，不作跨机器横评（§2 读数须知）。

## 1. 结果汇总（当前 HEAD 实测）

| 基准 | 形状 | 轮数 | p50 (ms) | p95 (ms) | 内存峰值 (MB) |
|---|---|---|---|---|---|
| linear_50 | 50 节点 handle_nulls 链 × 100 行 | 5 | 4642.5 | 4772.1 | 40.6 |
| parallel_8 | 严格扇出 8 分支聚合 × 10k 行 | 5 | 5842.7 | 5971.0 | 49.1 |
| pipeline_100k | 100k 行清洗+聚合（payload 4.7MB） | 3 | 15905.7 | 15933.9 | 140.8 |
| sse_1000 | 500 节点链终态回放 1006 事件 | 3 | 73.7 | 75.8 | 49.3 |

- 环境见 §2；口径见 §3；形状与数据见 §4；复现命令见 §5。
- parallel_8 首轮计时遍 p95=12446.7ms 为单轮环境尖峰（nearest-rank p95 =
  最差轮，min 6100.2/max 12446.7），复测紧分布（min 5811.8/max 5971.0）
  界定为 5971.0ms；内存峰值取自首轮 both 模式（49.1MB）。
- sse_1000 的 500 节点链一次性执行（setup）耗时 11.541s，为信息项，
  不在 SSE 计时窗内（§3 例外口径）。
- 与历史对照见 §7：本表与 B12 数据分块批（2026-11-24）复测 B 侧同水位
  （p50 偏差 <10%），确认 B12 优化成果在当前 HEAD 保持。

## 2. 环境声明

| 项 | 值 |
|---|---|
| 机型 | LENOVO 83AL（笔记本） |
| CPU | 13th Gen Intel Core i5-13500H（12C/16T） |
| 内存 | 16GB |
| OS | Windows 11（10.0.22631） |
| Python | 3.12.0（AMD64；conda `bd_agent` 环境） |
| 存储 | 本地文件系统（`local_file` 存储后端） |
| 服务 | 全栈真实 uvicorn（`create_app` 程序化启动）+ `wfp_sdk` 公共客户端 |
| 代码 | HEAD `638d137`（2026-12-08） |

**读数须知**：以上为单机笔记本实测数字，用于回归对照与容量级参考；
跨机器 / 跨环境绝对数字不可比，跨会话比较须同窗 A/B（§7 警示句）。

## 3. 口径与方法（两遍法）

- **两遍法**：计时遍不开 tracemalloc（纯墙钟）；内存遍基准进程与服务进程
  双双启用 `tracemalloc`，峰值 = max(客户端峰值, 服务端峰值)。
  tracemalloc 只计 Python 堆分配，不含 C 堆 / OS RSS。
- **计时指标**：`start_instance` → 终态 `succeeded` 的墙钟（含 POST / 轮询，
  轮询间隔 0.05s）；p50/p95 为 nearest-rank（无插值——样本量小且口径透明），
  先跑 1 预热轮不入统计。
- **轮数**：计时遍轮数见表（linear_50 / parallel_8 为 5，pipeline_100k /
  sse_1000 为 3）；内存遍 1 轮。
- **链级 env 覆盖**（harness 注入）：`STORAGE_BACKEND=local_file`、
  `WORKFLOW_MAX_NODES=600`、临时 `LOCAL_STORAGE_ROOT`（测后清理）。
- **SSE 例外口径**：500 节点链一次性执行到终态为 setup 段（不入计时窗），
  计时段为同一终态实例的 SSE 回放整流消费（事件集恒定，执行抖动隔离）。

## 4. 四基准形状与合成数据标注

| 基准 | 工作流形状 | 数据 |
|---|---|---|
| linear_50 | trigger → t1..t50（handle_nulls 链）→ output_display | 播种 100 行 |
| parallel_8 | trigger → fork → b1..b8（aggregate，严格扇出）→ parallel_join(wait_all) → output_display | 播种 10,000 行 |
| pipeline_100k | trigger → handle_nulls(drop_row) → aggregate → output_display | 播种 100,000 行（payload 4.7MB） |
| sse_1000 | trigger → t1..t500（handle_nulls 链）→ output_display | 空数据集（0 行；度量为 SSE 序列化/传输/解析吞吐，与数据内容无关） |

**合成数据声明（非真实业务数据）**：全部确定性生成（`_bench_common.make_rows`：
`{id, category(8 桶 cat_0..cat_7), value((i×37) mod 1000)}`），同参数重跑
字节级一致；`with_nulls=True`（仅 pipeline_100k）每 20 行注入 `value=None`、
每 25 行注入 `category=None` → `handle_nulls(drop_row)` 实际剔除 ~9% 行，
清洗非空转。合成数据不代表真实业务分布。

## 5. 复现

```bash
python scripts/perf/bench_linear_50.py --mode both --json
python scripts/perf/bench_parallel_8.py --mode both --json
python scripts/perf/bench_pipeline_100k.py --mode both --json
python scripts/perf/bench_sse_1000.py --mode both --json
```

- `--mode both` = 计时遍 + 内存遍（默认）；`--rounds N` 调计时轮数；
  `--out FILE` 另存纯 JSON；`--keep-temp` 保留临时目录（服务日志/峰值文件）。
- 脚本自带服务生命周期（起/停/健康检查/优雅停机），无需手工起服务。
- 默认端口 8320；被占用或被系统保留时以 `--port` 换口（本页实测即遇默认口
  被系统级保留无法绑定，改用 8321——回环地址，对度量无影响）。
- 依赖：平台运行依赖（fastapi / uvicorn / pydantic-settings / httpx / PyYAML）；
  Python 3.10+（本页实测 3.12.0）。

## 6. 已知特性（读数须知）

以下为实测确认的平台行为，直接影响上表数字的解读：

1. **local_file 检查点读写路径不对称**
   读路径（`latest_for_instance` / `get` / `list_for_instance`）为每调用
   O(n) 反序列化；写路径自 B12（2026-11-24）引入 `rounds.idx` 侧车索引后
   同轮判定 O(1) 命中（原每步 O(n²) 重解析已消除——linear_50 p50 −77%
   实证，见 §7.2）。postgres 后端无此问题（唯一索引 `ON CONFLICT` O(1) 追加）。
2. **共享状态与检查点体积**
   链式 data_transform 的各级输出全部驻留 `node_outputs`，检查点体积随
   链长×数据量增长（linear_50 实测平均 260KB/检查点、最大 499KB，B8c 口径）。
   B12 的快照结构共享（`SharedState.snapshot` 值引用共享）消除了每检查点
   ~95MB 深拷贝瞬态——pipeline_100k 内存峰值 247.8→140.7MB（−43%）实证；
   磁盘检查点仍为 JSON 全量序列化。
3. **执行期事件循环占用**
   执行链同步 I/O（检查点/事件落盘）无真正挂起点，实例执行期间事件循环被
   长期占用，`POST /instances` 响应被推迟到执行结束后才返回——计时指标
   ≈ 实例执行全长，客户端超时须按此设定。
4. **节点数上限与 SSE 基准的 spec 版本**
   spec `1.1` 定义节点数硬上限 200（`yaml_workflow_parser.py`）；500 节点
   SSE 基准走 spec `1.0`（上限读 `WORKFLOW_MAX_NODES`，harness 置 600）。

## 7. 历史优化对照

### 7.1 B8c 首次基线（2026-11-22，同机，Python 3.12.0）

| 基准 | p50 (ms) | p95 (ms) | 内存峰值 (MB) |
|---|---|---|---|
| linear_50 | 21437.2 | 21759.9 | 42.3 |
| parallel_8 | 15212.3 | 15872.8 | 59.7 |
| pipeline_100k | 26331.5 | 27281.2 | 247.8 |
| sse_1000 | 76.0 | 85.3 | 48.8 |

### 7.2 B12 数据分块批 A/B 复测（2026-11-24，A/B 同窗 worktree 对照）

| 基准 | p50 (ms) A → B | p95 (ms) A → B | 备注 |
|---|---|---|---|
| linear_50 | 21543.8 → 5042.2（−77%） | 32799.0 → 7501.6（−77%） | D7.2 索引消除 O(n²) 重解析 |
| parallel_8 | 17324.4 → 5724.9（−67%） | 17780.0 → 5959.2（−67%） | 同上 |
| pipeline_100k | 27881.4 → 16351.8（−41%） | 28297.4 → 16734.9（−41%） | 4 轮/侧 |
| sse_1000 | 81.4 → 68.0（−16%） | 86.1 → 71.5（−17%） | setup 执行 45.1s → 11.0s（4.1×） |

- B12 变更集：取数游标化 + 快照结构共享 + 变换行数守卫 + 检查点写路径
  D7-lite（`rounds.idx`）；pipeline_100k 内存 B = 140.7MB ×2（零方差），
  memory gate ≤150MB 达成。
- **跨会话警示**：运行间方差受 OS 缓存 / 分配器状态影响（pipeline_100k
  内存 A 侧冷/暖差 22.3MB）；绝对数字比较须同窗 A/B。§1 当前数字与
  B12 B 侧 p50 偏差 <10%，确认优化成果保持。

## 8. 相关文档

- [双运行时边界声明](dual-runtime-boundaries.md)（resume / rollback / replay 等子集外语义）
- [等价复现（wfp equivalence）](equivalence-repro.md)（c-series C3：13 检查套件 + 单 YAML 对比）
- [等价矩阵与 E1~E5 口径](langgraph-equivalence-matrix.md)
- [C 系列路线](roadmap-c-series-2026-11.md)（本页为 C5 交付物）
