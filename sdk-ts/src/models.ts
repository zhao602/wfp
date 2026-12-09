// =============================================================================
// wfp-sdk-ts 数据模型（src/models.ts）
//
// 职责：镜像平台 REST 响应形态（docs/sdk-contract.md §1/§4）——纯类型层
//       （零映射层：字段名与平台路由响应逐字一致 snake_case；平台响应
//       只增字段时旧版 SDK 类型不破——结构化视图天然宽容）。
// 镜像源：sdk/wfp_sdk/models.py（字段名与可空性逐条对照）。
// 纪律：严格 3 方法面只建模所需模型（submit/start/stream + 422 问题清单）。
// =============================================================================

/** YAML 源位置（行列 1 起算）。 */
export interface SourceLocation {
  line: number;
  column: number;
}

/** 单条校验问题（镜像 domain/models/common.py ValidationIssue；422
 *  details.issues 条目）。 */
export interface ValidationIssue {
  code: string;
  severity: string;
  message: string;
  node_id?: string | null;
  edge_id?: string | null;
  location?: SourceLocation | null;
  field?: string | null;
}

/** 定义提交回执（POST /workflows 成功响应）。 */
export interface DefinitionSubmission {
  definition_id: string;
  definition_version?: number | null;
}

/** 实例状态快照（POST /instances 成功响应）。 */
export interface InstanceInfo {
  instance_id: string;
  definition_id?: string | null;
  status: string;
  started_at?: string | null;
  finished_at?: string | null;
}

/** 执行事件（SSE 帧形态）。 */
export interface ExecutionEvent {
  event_id: string;
  instance_id: string;
  event_type: string;
  node_id?: string | null;
  timestamp?: string | null;
  payload?: Record<string, unknown> | null;
}
