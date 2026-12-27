const API_ROOT = (import.meta.env.VITE_API_BASE_URL ?? "/api").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  detail: unknown;
  code: string;

  constructor(status: number, message: string, detail: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.code = extractCode(detail);
  }
}

function extractCode(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const value = detail as Record<string, unknown>;
    if (typeof value.code === "string") return value.code;
    if (typeof value.message === "string") return value.message;
  }
  return "";
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (typeof error.detail === "string") {
      return humanizeCode(error.detail);
    }
    if (error.detail && typeof error.detail === "object") {
      const detail = error.detail as Record<string, unknown>;
      if (typeof detail.message === "string" && detail.message && detail.message !== detail.code) {
        return detail.message;
      }
      if (typeof detail.code === "string" && detail.code) return humanizeCode(detail.code);
      if (Array.isArray(detail.errors) && detail.errors.length) {
        const first = detail.errors[0] as Record<string, unknown>;
        return `第 ${first.line ?? "-"} 行 ${first.field ?? ""}：${first.reason ?? ""}`;
      }
    }
    return humanizeCode(error.message);
  }
  if (error instanceof Error && error.message) return error.message;
  return "请求失败，请稍后重试";
}

function humanizeCode(code: string): string {
  const labels: Record<string, string> = {
    not_found: "资源不存在或无权访问",
    dataset_exists: "数据集名称已存在",
    invalid_dataset_import: "数据集导入校验失败",
    unsupported_file_format: "仅支持 JSONL、JSON、CSV 文件",
    file_too_large: "文件超过大小限制",
    invalid_run: "评测配置不合法",
    comparison_incompatible: "基线与候选必须使用同一数据集版本",
    comparison_invalid: "基线与候选不能相同",
    report_not_found: "尚未生成报告",
    judge_model_not_found: "评审模型不存在",
    judge_model_name_exists: "评审模型名称已存在",
    invalid_judge_model: "评审模型配置不合法",
    judge_test_failed: "评审模型连接失败",
    judge_credential_unavailable: "评审模型凭据不可用",
    judge_upstream_error: "评审模型返回错误",
    permission_denied: "操作权限不足",
  };
  return labels[code] ?? `操作失败（${code}）`;
}

async function parseBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function requestHeaders(init: RequestInit): Headers {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  headers.set("Accept", "application/json");
  headers.set("X-Requested-With", "XMLHttpRequest");
  return headers;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_ROOT}${path}`, {
    ...init,
    headers: requestHeaders(init),
    credentials: "omit",
  });
  if (response.status === 204) return undefined as T;
  const body = await parseBody(response);
  if (!response.ok) {
    const detail =
      body && typeof body === "object" && "detail" in body
        ? (body as { detail: unknown }).detail
        : body;
    throw new ApiError(response.status, errorMessage(new ApiError(response.status, "", detail)), detail);
  }
  return body as T;
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const response = await fetch(`${API_ROOT}${path}`, {
    headers: requestHeaders({}),
    credentials: "omit",
  });
  if (!response.ok) {
    const body = await parseBody(response);
    const detail =
      body && typeof body === "object" && "detail" in body
        ? (body as { detail: unknown }).detail
        : body;
    throw new ApiError(response.status, errorMessage(new ApiError(response.status, "", detail)), detail);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
