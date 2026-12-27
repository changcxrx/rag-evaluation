import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Database, Loader2, Search, Server, SquareArrowOutUpRight } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import type { Dataset, Page, Target } from "../lib/types";
import { shortId } from "../lib/format";
import { Modal } from "../ui/Modal";
import { EmptyState } from "../ui/Primitives";

export function GlobalSearch({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [targets, setTargets] = useState<Target[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) window.setTimeout(() => inputRef.current?.focus(), 60);
    else {
      setQuery("");
      setDatasets([]);
      setTargets([]);
      setError("");
    }
  }, [open]);

  useEffect(() => {
    if (!open || query.trim().length < 1) {
      setDatasets([]);
      setTargets([]);
      setLoading(false);
      setError("");
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      setError("");
      Promise.all([
        api<Page<Dataset>>(`/v1/datasets?page=1&page_size=5&query=${encodeURIComponent(query.trim())}`),
        api<Page<Target>>(`/v1/targets?page=1&page_size=5&query=${encodeURIComponent(query.trim())}`),
      ])
        .then(([datasetPage, targetPage]) => {
          if (!active) return;
          setDatasets(datasetPage.items);
          setTargets(targetPage.items);
        })
        .catch((err) => { if (active) setError(errorMessage(err)); })
        .finally(() => { if (active) setLoading(false); });
    }, 220);
    return () => { active = false; window.clearTimeout(timer); };
  }, [query, open]);

  const go = (path: string) => {
    onClose();
    navigate(path);
  };

  return (
    <Modal open={open} onClose={onClose} title="搜索资源">
      <div className="relative">
        <Search size={15} className="pointer-events-none absolute left-3 top-2.5 text-muted" />
        <input
          ref={inputRef}
          className="input pl-9"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="输入数据集或评测目标名称"
        />
      </div>
      <div className="mt-4 min-h-[120px]">
        {loading ? (
          <div className="flex items-center gap-2 py-8 text-xs text-muted">
            <Loader2 size={14} className="animate-spin" /> 搜索中
          </div>
        ) : error ? (
          <p className="py-6 text-xs text-danger">{error}</p>
        ) : !query.trim() ? (
          <EmptyState compact title="输入关键词开始搜索" description="支持按名称搜索数据集和评测目标。" />
        ) : datasets.length || targets.length ? (
          <div className="space-y-4">
            {datasets.length ? (
              <div>
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted">数据集</p>
                {datasets.map((item) => (
                  <button
                    key={item.dataset_id}
                    type="button"
                    className="flex w-full items-center gap-3 rounded-md px-2 py-2 text-left hover:bg-[#f6f8fa]"
                    onClick={() => go(`/datasets/${item.dataset_id}`)}
                  >
                    <Database size={15} className="text-muted" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-ink">{item.name}</span>
                      <span className="mono block text-muted">{shortId(item.dataset_id)}</span>
                    </span>
                    <SquareArrowOutUpRight size={13} className="text-muted" />
                  </button>
                ))}
              </div>
            ) : null}
            {targets.length ? (
              <div>
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted">评测目标</p>
                {targets.map((item) => (
                  <button
                    key={item.target_id}
                    type="button"
                    className="flex w-full items-center gap-3 rounded-md px-2 py-2 text-left hover:bg-[#f6f8fa]"
                    onClick={() => go(`/targets/${item.target_id}`)}
                  >
                    <Server size={15} className="text-muted" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-ink">{item.name}</span>
                      <span className="mono block text-muted">{shortId(item.target_id)}</span>
                    </span>
                    <SquareArrowOutUpRight size={13} className="text-muted" />
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : (
          <EmptyState compact title="没有匹配结果" description="尝试更短的关键词。" />
        )}
      </div>
    </Modal>
  );
}
