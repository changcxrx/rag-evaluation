import { useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";

import { jsonPretty } from "../lib/format";

export function CopyButton({ value, label = "复制" }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };
  return (
    <button type="button" className="btn btn-sm" onClick={() => void copy()}>
      {copied ? <Check size={12} /> : <Copy size={12} />}
      {copied ? "已复制" : label}
    </button>
  );
}

export function JsonViewer({
  value,
  title,
  collapsed = true,
}: {
  value: unknown;
  title?: ReactNode;
  collapsed?: boolean;
}) {
  const text = jsonPretty(value);
  return (
    <details className="rounded-md border border-line bg-[#f6f8fa]" open={!collapsed}>
      <summary className="flex cursor-pointer items-center justify-between gap-3 px-3 py-2 text-xs font-medium text-ink">
        <span>{title ?? "JSON"}</span>
        <CopyButton value={text} />
      </summary>
      <pre className="scroll-thin max-h-[420px] overflow-auto border-t border-line p-3 font-mono text-[11px] leading-5 text-ink">
        {text}
      </pre>
    </details>
  );
}

export function CodeBlock({
  value,
  title,
  maxHeight = 360,
}: {
  value: string;
  title?: ReactNode;
  maxHeight?: number;
}) {
  return (
    <div className="overflow-hidden rounded-md border border-line">
      <div className="flex items-center justify-between gap-3 border-b border-line bg-[#f6f8fa] px-3 py-2 text-xs font-medium text-ink">
        <span>{title ?? "内容"}</span>
        <CopyButton value={value} />
      </div>
      <pre
        className="scroll-thin overflow-auto whitespace-pre-wrap break-words bg-surface p-3 font-mono text-[11px] leading-5 text-ink"
        style={{ maxHeight }}
      >
        {value || "—"}
      </pre>
    </div>
  );
}
