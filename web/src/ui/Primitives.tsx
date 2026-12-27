import type { ReactNode } from "react";
import { AlertTriangle, Inbox, Loader2, RotateCw } from "lucide-react";

import { formatScore, statusLabel } from "../lib/format";

export function PageHeader({
  title,
  actions,
  eyebrow,
  description,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        {eyebrow && typeof eyebrow !== "string" ? <div className="mb-1.5 text-xs font-medium text-muted">{eyebrow}</div> : null}
        <h1 className="page-title">{title}</h1>
        {description && <div className="page-desc break-words">{description}</div>}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function Section({
  title,
  description,
  actions,
  children,
  className = "",
}: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card min-w-0 ${className}`}>
      {title || actions ? (
        <div className="panel-header">
          <div>
            {title ? <h2 className="section-title">{title}</h2> : null}
            {description && <div className="mt-1 text-xs leading-5 text-muted">{description}</div>}
          </div>
          {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function StatusBadge({
  status,
  label,
  tone,
}: {
  status?: string | null;
  label?: string;
  tone?: "success" | "danger" | "warning" | "accent" | "neutral" | "plum";
}) {
  const resolved = tone ?? statusTone(status);
  const styles: Record<string, string> = {
    success: "border-success/25 bg-success-soft text-success",
    danger: "border-danger/25 bg-danger-soft text-danger",
    warning: "border-warning/25 bg-warning-soft text-warning",
    accent: "border-accent/25 bg-accent-soft text-accent",
    neutral: "border-line bg-[#f6f8fa] text-muted",
    plum: "border-plum/25 bg-[#fbefff] text-plum",
  };
  return (
    <span className={`inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-md px-2 text-xs font-medium ${styles[resolved]}`}>
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
      {label ?? statusLabel(status)}
    </span>
  );
}

export function statusTone(status?: string | null): "success" | "danger" | "warning" | "accent" | "neutral" | "plum" {
  if (!status) return "neutral";
  if (["completed", "ready", "success", "succeeded", "ok", "healthy"].includes(status)) return "success";
  if (["failed", "error", "scoring_failed", "execution_failed", "unhealthy"].includes(status)) return "danger";
  if (["partial", "warning", "not_applicable", "canceled", "disabled"].includes(status)) return "warning";
  if (["running", "scoring", "queued", "dispatching"].includes(status)) return "accent";
  if (["pending", "not_started"].includes(status)) return "neutral";
  return "plum";
}

export function MetricValue({
  value,
  status,
  digits = 3,
}: {
  value: number | null | undefined;
  status?: string | null;
  digits?: number;
}) {
  if (status && status !== "completed") {
    if (status === "not_applicable") return <span className="text-xs text-muted">不适用</span>;
    if (status === "scoring_failed") return <span className="text-xs text-danger">评分失败</span>;
    if (status === "execution_failed") return <span className="text-xs text-danger">执行失败</span>;
    return <span className="text-xs text-muted">{statusLabel(status)}</span>;
  }
  if (value === null || value === undefined) return <span className="text-muted">—</span>;
  return <span className="font-mono text-[12px] tabular-nums text-ink">{formatScore(value).slice(0, 2 + digits)}</span>;
}

export function KeyValue({
  label,
  children,
  mono = false,
}: {
  label: ReactNode;
  children: ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="min-w-0 py-1.5">
      <dt className="text-[11px] font-medium uppercase tracking-wide text-muted">{label}</dt>
      <dd className={`mt-0.5 break-words text-[13px] text-ink ${mono ? "mono" : ""}`}>{children ?? "—"}</dd>
    </div>
  );
}

export function EmptyState({
  title = "暂无数据",
  description,
  action,
  compact = false,
}: {
  title?: string;
  description?: string;
  action?: ReactNode;
  compact?: boolean;
}) {
  return (
    <div className={`flex flex-col items-center justify-center px-6 text-center ${compact ? "py-10" : "py-16"}`}>
      <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-full border border-line bg-[#f6f8fa] text-muted">
        <Inbox size={17} />
      </div>
      <p className="text-[13px] font-semibold text-ink">{title}</p>
      {description ? <p className="mt-1 max-w-md text-xs leading-5 text-muted">{description}</p> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function LoadingState({ label = "加载中" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-14 text-[13px] text-muted">
      <Loader2 size={16} className="animate-spin" />
      {label}
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <AlertTriangle size={20} className="text-danger" />
      <p className="mt-3 max-w-xl text-[13px] leading-5 text-ink">{message}</p>
      {onRetry ? (
        <button type="button" className="btn btn-sm mt-4" onClick={onRetry}>
          <RotateCw size={13} /> 重试
        </button>
      ) : null}
    </div>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  counts,
}: {
  tabs: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  counts?: Partial<Record<T, number>>;
}) {
  return (
    <div className="scroll-thin flex overflow-x-auto border-b border-line">
      {tabs.map((tab) => (
        <button
          key={tab.value}
          type="button"
          className={`tab ${value === tab.value ? "tab-active" : ""}`}
          aria-pressed={value === tab.value}
          onClick={() => onChange(tab.value)}
        >
          {tab.label}
          {counts?.[tab.value] !== undefined ? (
            <span className="ml-1.5 rounded-full bg-[#eaeef2] px-1.5 py-0.5 text-[10px] tabular-nums text-muted">
              {counts[tab.value]}
            </span>
          ) : null}
        </button>
      ))}
    </div>
  );
}

export function Pagination({
  page,
  pages,
  total,
  onChange,
}: {
  page: number;
  pages: number;
  total: number;
  onChange: (page: number) => void;
}) {
  if (pages <= 1) {
    return <div className="px-4 py-2.5 text-xs text-muted">共 {total} 条</div>;
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2.5 text-xs text-muted">
      <span>共 {total} 条 · 第 {page} / {pages} 页</span>
      <div className="flex items-center gap-1">
        <button type="button" className="btn btn-sm" disabled={page <= 1} onClick={() => onChange(page - 1)}>
         上一页
        </button>
        <button type="button" className="btn btn-sm" disabled={page >= pages} onClick={() => onChange(page + 1)}>
         下一页
        </button>
      </div>
    </div>
  );
}
