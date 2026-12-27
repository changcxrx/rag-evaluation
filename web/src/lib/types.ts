export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
  pages: number;
}

export interface Dataset {
  dataset_id: string;
  name: string;
  description: string | null;
  latest_version_no: number;
  version_count: number;
  sample_count: number;
  latest_version_id: string | null;
  dataset_hash: string | null;
  created_at: string;
  updated_at: string;
}

export interface DatasetVersion {
  version_id: string;
  dataset_id: string;
  version_no: number;
  file_name: string;
  file_format: string;
  file_hash: string;
  file_size: number;
  dataset_hash: string | null;
  total_rows: number;
  valid_rows: number;
  invalid_rows: number;
  warning_count: number;
  import_status: string;
  comment: string | null;
  created_at: string;
}

export interface DatasetSample {
  sample_id: string;
  seq: number;
  input: string;
  expected_output: string | null;
  context: unknown[] | null;
  additional_metadata: Record<string, unknown> | null;
  warnings: unknown[] | null;
  content_hash: string | null;
}

export interface Target {
  target_id: string;
  name: string;
  description: string | null;
  base_url: string;
  adapter_name: string | null;
  auth_type: string;
  contract_version: string | null;
  enabled: boolean;
  verify_tls: boolean;
  timeout_ms: number;
  max_concurrency: number;
  health_status: string;
  last_probe_at: string | null;
  last_probe_error: string | null;
  product_version: string | null;
  build_version: string | null;
  git_commit: string | null;
  capabilities: Record<string, unknown> | null;
  credential_fingerprint: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProbeResult {
  target_id: string;
  adapter_name: string;
  contract_version: string;
  health_status: string;
  product_version: string | null;
  build_version: string | null;
  git_commit: string | null;
  capabilities: Record<string, unknown>;
  error: string | null;
}

export interface CatalogResponse {
  items: Record<string, unknown>[];
  total: number;
}

export interface Snapshot {
  snapshot_id: string;
  target_name: string;
  base_url_display: string;
  product_version: string | null;
  build_version: string | null;
  api_contract_version: string | null;
  chat_id: string | null;
  assistant_name: string | null;
  model: Record<string, unknown> | null;
  prompt_hash: string | null;
  judge_snapshot: Record<string, unknown> | null;
  snapshot_status: string;
  unavailable_fields: string[];
  captured_at: string;
}

export interface Run {
  run_id: string;
  target_id: string;
  target_snapshot_id: string | null;
  dataset_id: string;
  version_id: string;
  chat_id: string;
  adapter_name: string;
  judge_model_id: string | null;
  metric_names: string[];
  metric_rule_versions: Record<string, string>;
  status: string;
  case_count: number;
  total_cases: number;
  pending_cases: number;
  running_cases: number;
  completed_cases: number;
  successful_cases: number;
  failed_cases: number;
  finished_cases: number;
  progress: number;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested_at: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface Batch {
  batch_id: string;
  batch_no: number;
  case_ids: string[];
  status: string;
  attempt: number;
  dispatched_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface RunDetail extends Run {
  snapshot: Snapshot | null;
  batches: Batch[];
}

export interface RunProgress {
  run_id: string;
  total_cases: number;
  pending_cases: number;
  running_cases: number;
  completed_cases: number;
  failed_cases: number;
  finished_cases: number;
  progress: number;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
}

export interface CaseSummary {
  case_id: string;
  batch_no: number;
  question: string;
  expected_output: string | null;
  actual_output: string | null;
  execution_status: string;
  case_status: string;
  failure_kind: string | null;
  latency_ms: number;
  target_request_id: string | null;
  target_http_status: number | null;
  error_message: string | null;
  context_scope: string | null;
  chunk_count: number;
  finished_at: string | null;
}

export interface CaseDetail extends CaseSummary {
  golden_context: unknown;
  retrieval_context: unknown;
  evidence_knowledge: string | null;
  evidence_chunks: unknown;
  retrieval_rankings: unknown;
  token_usage: unknown;
  capabilities_used: string[];
  target_version: unknown;
  target_trace_id: string | null;
  execution_hash: string | null;
  extra: Record<string, unknown> | null;
}

export interface MetricSummaryItem {
  metric_name: string;
  metric_group: string;
  rule_version: string;
  total: number;
  scored: number;
  avg_score: number | null;
  passed: number;
  pass_rate: number | null;
  not_applicable: number;
  scoring_failed: number;
  execution_failed: number;
}

export interface MetricSummary {
  run_id: string;
  status: string;
  scoring_status: string;
  metric_count: number;
  total_cases: number;
  scored_results: number;
  overall_avg_score: number | null;
  items: MetricSummaryItem[];
}

export interface MetricResult {
  result_id: string;
  run_id: string;
  case_id: string;
  metric_name: string;
  metric_group: string;
  score: number | null;
  threshold: number | null;
  passed: boolean | null;
  reason: string;
  status: string;
  judge_model: string | null;
  rule_version: string | null;
  context_source: string | null;
  error_message: string;
  token_usage: Record<string, unknown> | null;
  prompt_hash: string | null;
  extra: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ScoringStatus {
  run_id: string;
  status: string;
  scoring_status: string;
  metric_count: number;
  total_cases: number;
  expected_results: number;
  result_count: number;
  completed: number;
  not_applicable: number;
  scoring_failed: number;
  execution_failed: number;
  cancel_requested: boolean;
}

export interface CaseMetricResponse {
  run_id: string;
  case_id: string;
  question: string;
  items: MetricResult[];
}

export interface MetricCatalogItem {
  name: string;
  group: string;
  context_source: string;
  threshold: number;
  default_threshold: number;
  rule_version: string;
  requires_context: boolean;
  requires_expected: boolean;
  requires_constraints: boolean;
  deepeval_class: string | null;
  criteria: string;
  steps: string[];
}

export interface JudgeModelParams {
  temperature?: number;
  max_tokens?: number | null;
  timeout?: number;
}

export interface JudgeModel {
  judge_model_id: string;
  name: string;
  provider: string;
  base_url: string;
  model_name: string;
  enabled: boolean;
  has_api_key: boolean;
  params: JudgeModelParams;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface JudgeModelList {
  items: JudgeModel[];
  total: number;
}

export interface JudgeTestResult {
  ok: boolean;
  model: string;
  content: string;
  usage: Record<string, number>;
  latency_ms: number;
}

export interface ReportVersion {
  report_id: string;
  report_version: number;
  report_status: string;
  generated_at: string;
  content_hash: string;
}

export interface MetricOverview {
  metric_name: string;
  metric_group: string | null;
  metric_version: string | null;
  metric_versions: string[];
  threshold: number | null;
  total_cases: number;
  scored_count: number;
  applicable_cases: number;
  not_applicable_count: number;
  scoring_failed_count: number;
  execution_failed_count: number;
  pass_rate: number | null;
  passed_count: number;
  mean: number | null;
  median: number | null;
  min: number | null;
  max: number | null;
  stddev: number | null;
  distribution: { buckets: { label: string; count: number; ratio: number }[]; total: number };
}

export interface RunReport {
  report_id: string;
  workspace_id: string;
  run_id: string;
  report_type: string;
  report_version: number;
  report_status: string;
  summary: Record<string, any>;
  report_content: Record<string, any>;
  content_hash: string;
  generated_at: string;
  case_count: number;
  returned_case_count: number;
  cases: Record<string, any>[];
}

export interface Comparison {
  comparison_id: string;
  workspace_id: string;
  comparison_name: string;
  baseline_run_id: string;
  candidate_run_id: string;
  status: string;
  compatibility: Record<string, any>;
  summary: Record<string, any>;
  report_id: string;
  report_version: number;
  generated_at: string;
  content_hash: string;
  report_content: Record<string, any>;
  case_count: number;
  cases: Record<string, any>[];
}

export interface ComparisonListItem {
  comparison_id: string;
  comparison_name: string;
  baseline_run_id: string;
  candidate_run_id: string;
  status: string;
  report_id: string;
  report_version: number;
  content_hash: string;
  created_at: string;
  compatibility: Record<string, any>;
  summary: Record<string, any>;
}
