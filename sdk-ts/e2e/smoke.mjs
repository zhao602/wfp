// =============================================================================
// sdk-ts e2e smoke（sdk-ts/e2e/smoke.mjs，C6 T2）
//
// 职责：对运行中的平台服务（env WFP_BASE_URL）跑一遍 TS 客户端最小 3 方法面
//       端到端链路：submitDefinition → startInstance → streamEvents——断言
//       事件流非空、含 INSTANCE_STARTED、末事件 INSTANCE_COMPLETED
//       （STREAM_END = 迭代自然结束）。
// 加载策略（design D6）：Node 无法直接 import .ts 源（src 为无扩展名相对
//       导入，Node ESM 要求显式扩展名）——脚本内即时 tsc 编译 src/index.ts
//       为 CJS 至系统临时目录，createRequire 加载，用毕清理（仓库内零构建
//       产物，design D1 不破坏）。
// 纪律：WFP_BASE_URL 未设置 / sdk-ts 依赖未安装 → 打印 skip 说明退出非零
//       （防误绿）；断言失败 → 非零退出并打印明细。
// 执行：node sdk-ts/e2e/smoke.mjs（harness --smoke 对两副本各跑一次）。
// =============================================================================

import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG_ROOT = join(HERE, "..");
const SRC_ENTRY = join(PKG_ROOT, "src", "index.ts");
const TSC_JS = join(PKG_ROOT, "node_modules", "typescript", "lib", "tsc.js");

const BASE_URL = process.env.WFP_BASE_URL;

function skip(message, code) {
  console.error(`skip: ${message} (exit non-zero to avoid false green)`);
  process.exit(code);
}

function fail(message) {
  console.error(`SMOKE FAIL: ${message}`);
  return 1;
}

async function main() {
  if (!BASE_URL) {
    skip("WFP_BASE_URL is not set - smoke needs a running platform instance", 1);
  }
  if (!existsSync(TSC_JS)) {
    skip("sdk-ts dependencies missing - run `npm install` in sdk-ts first", 2);
  }
  const outDir = mkdtempSync(join(tmpdir(), "wfp-sdk-ts-smoke-"));
  try {
    // --- 1. 即时编译：src/index.ts -> CJS（临时目录，finally 清理）--------
    const compile = spawnSync(
      process.execPath,
      [
        TSC_JS,
        "--module", "commonjs",
        "--target", "es2022",
        "--moduleResolution", "node",
        "--lib", "es2022,dom",
        "--skipLibCheck",
        "--strict",
        "--outDir", outDir,
        SRC_ENTRY,
      ],
      { encoding: "utf8" }
    );
    if (compile.status !== 0) {
      return fail(
        `tsc compile failed (status ${compile.status})\n` +
          `${compile.stdout}\n${compile.stderr}`
      );
    }

    // --- 2. 加载编译产物（createRequire 走 CJS）----------------------------
    const require = createRequire(import.meta.url);
    const { WorkflowClient } = require(join(outDir, "index.js"));

    // --- 3. submit -> start -> stream --------------------------------------
    const client = new WorkflowClient({ baseUrl: BASE_URL });
    const definitionId = `wf_sdk_ts_smoke_${Date.now()}`;
    const yamlText = buildWorkflowYaml(definitionId);
    const submission = await client.submitDefinition(yamlText);
    if (submission.definition_id !== definitionId) {
      return fail(
        `definition_id mismatch - expected ${definitionId},` +
          ` got ${submission.definition_id}`
      );
    }
    const info = await client.startInstance(definitionId, yamlText, {
      inputs: { raw_data: makeRows(120) },
    });
    const types = [];
    for await (const event of client.streamEvents(info.instance_id)) {
      types.push(event.event_type);
    }

    // --- 4. 断言：非空 + INSTANCE_STARTED + 末事件 INSTANCE_COMPLETED ------
    const problems = [];
    if (types.length === 0) {
      problems.push("event stream is empty");
    }
    if (!types.includes("INSTANCE_STARTED")) {
      problems.push("INSTANCE_STARTED missing from stream");
    }
    if (types[types.length - 1] !== "INSTANCE_COMPLETED") {
      problems.push(
        `last event is ${types[types.length - 1] ?? "none"},` +
          " expected INSTANCE_COMPLETED"
      );
    }
    if (problems.length > 0) {
      return fail(`${problems.join("; ")}\nevent types: ${JSON.stringify(types)}`);
    }
    console.log(
      `SMOKE OK base=${BASE_URL} definition=${definitionId}` +
        ` instance=${info.instance_id} events=${types.length}` +
        ` types=${types.join(",")}`
    );
    return 0;
  } catch (err) {
    return fail(err && err.stack ? err.stack : String(err));
  } finally {
    rmSync(outDir, { recursive: true, force: true });
  }
}

function makeRows(count) {
  // 确定性合成行（_bench_common.make_rows 同式）：每 20 行 value 置 null、
  // 每 25 行 category 置 null——handle_nulls(drop_row) 实际剔除行。
  const rows = [];
  for (let i = 0; i < count; i += 1) {
    const row = { id: i, category: `cat_${i % 8}`, value: (i * 37) % 1000 };
    if (i % 20 === 0) {
      row.value = null;
    }
    if (i % 25 === 0) {
      row.category = null;
    }
    rows.push(row);
  }
  return rows;
}

function buildWorkflowYaml(definitionId) {
  // 与 harness 工作流同形（_bench_common.build_pipeline_definition）：
  // trigger → handle_nulls(drop_row) → aggregate → display；ASCII-only。
  return `spec_version: "1.1"
definition_id: ${definitionId}
name: sdk-ts e2e smoke
definition_version: 1
inputs:
  - name: raw_data
    type: array
    required: true
    description: seeded dataset (synthetic)
outputs:
  - name: aggregate_result
    type: object
    description: smoke output
nodes:
  - node_id: trigger_start
    name: manual trigger
    node_type: trigger
    configuration:
      trigger_type: manual
      input_template: {}
  - node_id: clean_data
    name: clean_data
    node_type: data_transform
    output_name: cleaned_data
    configuration:
      operation: handle_nulls
      input_dataset_reference: raw_data
      params:
        null_fields:
          - category
          - value
        null_value_scope:
          - none
          - empty
          - missing
        strategy: drop_row
  - node_id: aggregate_data
    name: aggregate_data
    node_type: data_transform
    output_name: aggregate_result
    configuration:
      operation: aggregate
      input_dataset_reference: cleaned_data
      params:
        group_by:
          - category
        aggregate_function: sum
        aggregate_field: value
  - node_id: display_result
    name: display_result
    node_type: output_display
    configuration:
      input_reference:
        - aggregate_result
      display_title: smoke output
edges:
  - edge_id: e1
    source_node_id: trigger_start
    target_node_id: clean_data
  - edge_id: e2
    source_node_id: clean_data
    target_node_id: aggregate_data
  - edge_id: e3
    source_node_id: aggregate_data
    target_node_id: display_result
`;
}

main().then(
  (code) => process.exit(code),
  (err) => {
    console.error(`SMOKE FAIL: ${err && err.stack ? err.stack : String(err)}`);
    process.exit(1);
  }
);
