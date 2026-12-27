export function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

export function runName(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}${pad(date.getHours())}${pad(date.getMinutes())}`;
}

export function shortDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatScore(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : value.toFixed(3);
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(2)} s`;
}

export function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(2)} MB`;
}

export function shortId(value?: string | null, length = 8): string {
  if (!value) return "—";
  return value.length <= length ? value : `${value.slice(0, length)}…`;
}

export function statusLabel(status?: string | null): string {
  const labels: Record<string, string> = {
    pending: "等待中",
    queued: "排队中",
    running: "运行中",
    completed: "已完成",
    partial: "部分完成",
    failed: "失败",
    canceled: "已取消",
    cancel_requested: "取消中",
    complete: "完整",
    ready: "就绪",
    scoring: "评分中",
    not_started: "未开始",
    not_applicable: "不适用",
    scoring_failed: "评分失败",
    execution_failed: "执行失败",
    succeeded: "成功",
    success: "成功",
    ok: "正常",
    healthy: "健康",
    degraded: "降级",
    unreachable: "不可达",
    unhealthy: "异常",
    disabled: "已停用",
    dispatching: "派发中",
    error: "错误",
    unknown: "未知",
  };
  return labels[status ?? ""] ?? status ?? "—";
}

export function groupingLabel(status?: string | null): string {
  if (!status) return "未知";
  if (["completed", "partial", "failed", "canceled"].includes(status)) return "已结束";
  if (["pending", "queued"].includes(status)) return "等待中";
  if (status === "running") return "运行中";
  return status;
}

export function metricLabel(name: string): string {
  const labels: Record<string, string> = {
    faithfulness: "忠实度",
    answer_correctness: "答案正确性",
    answer_relevancy: "答案相关性",
    answer_completeness: "答案完整性",
    contextual_precision: "上下文精确率",
    contextual_relevancy: "上下文相关性",
    contextual_recall: "上下文召回率",
    instruction_following: "指令遵循",
    recall_at_k: "召回率@K",
    hit_rate_at_k: "命中率@K",
    precision_at_k: "精确率@K",
    mrr: "平均倒数排名（MRR）",
    ndcg_at_k: "归一化折损累计增益@K",
    key_facts: "关键事实",
    evidence_groups: "证据组",
    expected_behavior: "预期行为",
  };
  return labels[name] ?? name;
}

export function metricShortLabel(name: string): string {
  const labels: Record<string, string> = {
    faithfulness: "忠实",
    answer_correctness: "正确",
    answer_relevancy: "相关",
    answer_completeness: "完整",
    contextual_precision: "上下文精确",
    contextual_relevancy: "上下文相关",
    contextual_recall: "上下文召回",
    instruction_following: "指令",
    recall_at_k: "召回@K",
    hit_rate_at_k: "命中@K",
    precision_at_k: "精确@K",
    mrr: "MRR",
    ndcg_at_k: "nDCG",
    key_facts: "事实",
    evidence_groups: "证据",
    expected_behavior: "行为",
  };
  return labels[name] ?? name;
}

export function metricGroupLabel(group?: string | null): string {
  const labels: Record<string, string> = {
    deepeval: "DeepEval",
    domain: "领域",
    retrieval: "检索",
  };
  return labels[group ?? ""] ?? group ?? "—";
}

export function truncate(value?: string | null, max = 90): string {
  if (!value) return "—";
  return value.length > max ? `${value.slice(0, max)}…` : value;
}

export function percentiles(values: number[]): { p50: number | null; p95: number | null; p99: number | null } {
  if (!values.length) return { p50: null, p95: null, p99: null };
  const sorted = [...values].sort((a, b) => a - b);
  const at = (ratio: number) => {
    const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(ratio * sorted.length) - 1));
    return sorted[index];
  };
  return { p50: at(0.5), p95: at(0.95), p99: at(0.99) };
}

export function jsonPretty(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  return JSON.stringify(value, null, 2);
}
