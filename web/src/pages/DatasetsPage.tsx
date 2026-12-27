import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Database, MoreHorizontal, Pencil, Plus, Search, Trash2 } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate } from "../lib/format";
import type { Dataset, Page } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { FormActions, FormGrid, Field } from "../ui/Form";
import { ConfirmDialog, Modal } from "../ui/Modal";
import { ErrorState, PageHeader, Pagination, Section } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

export function DatasetsPage() {
  const { notify } = useToast();
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<Dataset | null>(null);
  const [deleting, setDeleting] = useState<Dataset | null>(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");

  const { data, loading, error, reload } = useApiData(
    () => api<Page<Dataset>>(`/v1/datasets?page=${page}&page_size=20&query=${encodeURIComponent(query)}`),
    [page, query],
  );

  const applySearch = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    setQuery(search.trim());
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = {
      name: String(form.get("name") ?? "").trim(),
      description: String(form.get("description") ?? "").trim() || null,
    };
    setBusy(true);
    setFormError("");
    try {
      if (editing) {
        await api<Dataset>(`/v1/datasets/${editing.dataset_id}`, { method: "PATCH", body: JSON.stringify(body) });
        notify("success", "数据集已更新");
      } else {
        await api<Dataset>("/v1/datasets", { method: "POST", body: JSON.stringify(body) });
        notify("success", "数据集已创建");
      }
      setCreateOpen(false);
      setEditing(null);
      reload();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await api<void>(`/v1/datasets/${deleting.dataset_id}`, { method: "DELETE" });
      notify("success", "数据集已软删除");
      setDeleting(null);
      reload();
    } catch (err) {
      notify("error", errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const columns: Column<Dataset>[] = [
    {
      key: "name",
      header: "数据集",
      render: (item) => (
        <Link to={`/datasets/${item.dataset_id}`} className="block min-w-0">
          <span className="flex items-center gap-2 font-medium text-ink hover:text-accent">
            <Database size={14} className="text-muted" /> {item.name}
          </span>
        </Link>
      ),
      sortValue: (item) => item.name,
    },
    {
      key: "description",
      header: "描述",
      render: (item) => <span className="block max-w-[360px] truncate text-muted">{item.description || "—"}</span>,
    },
    { key: "samples", header: "样本数", render: (item) => <span className="tabular-nums">{item.sample_count}</span>, sortValue: (item) => item.sample_count },
    { key: "versions", header: "版本数", render: (item) => <span className="tabular-nums">{item.version_count}</span>, sortValue: (item) => item.version_count },
    { key: "hash", header: "最新版本", render: (item) => <span className="mono text-muted">v{item.latest_version_no}</span>, sortValue: (item) => item.latest_version_no },
    { key: "updated", header: "更新时间", render: (item) => <span className="text-muted">{formatDate(item.updated_at)}</span>, sortValue: (item) => item.updated_at },
    {
      key: "actions",
      header: "",
      render: (item) => (
        <div className="flex justify-end gap-1" onClick={(event) => event.stopPropagation()}>
          <Link to={`/datasets/${item.dataset_id}`} className="btn btn-ghost btn-sm" title="查看详情"><MoreHorizontal size={14} /></Link>
          <button type="button" className="btn btn-ghost btn-sm" title="编辑" onClick={() => { setEditing(item); setCreateOpen(true); }}><Pencil size={13} /></button>
          <button type="button" className="btn btn-ghost btn-sm text-danger" title="删除" onClick={() => setDeleting(item)}><Trash2 size={13} /></button>
        </div>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="数据集"
        eyebrow="资源 / 数据集"
        description="版本化维护评测样本。历史版本只读，导入后不可原地修改。"
        actions={<button type="button" className="btn btn-primary" onClick={() => { setEditing(null); setFormError(""); setCreateOpen(true); }}><Plus size={14} /> 新建数据集</button>}
      />
      <Section>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
          <form className="relative w-full max-w-sm" onSubmit={applySearch}>
            <Search size={14} className="pointer-events-none absolute left-3 top-2.5 text-muted" />
            <input className="input pl-9" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索数据集名称" />
          </form>
          <span className="text-xs text-muted">共 {data?.total ?? 0} 个数据集</span>
        </div>
        {error ? <ErrorState message={error} onRetry={reload} /> : (
          <DataTable
            rows={data?.items ?? []}
            columns={columns}
            rowKey={(item) => item.dataset_id}
            loading={loading}
            emptyTitle="暂无数据集"
            emptyDescription="创建数据集后，可导入 JSONL、JSON 或 CSV 样本。"
            footer={data ? <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} /> : null}
          />
        )}
      </Section>

      <Modal
        open={createOpen}
        onClose={() => { setCreateOpen(false); setEditing(null); }}
        title={editing ? "编辑数据集" : "新建数据集"}
        description={editing ? "名称与描述可修改，历史样本与版本不变。" : "创建一个新的数据集容器，随后导入版本。"}
        footer={
          <>
            <button type="button" className="btn" onClick={() => { setCreateOpen(false); setEditing(null); }}>取消</button>
            <button type="submit" form="dataset-form" className="btn btn-primary" disabled={busy}>{busy ? "保存中…" : "保存"}</button>
          </>
        }
      >
        <form id="dataset-form" onSubmit={(event) => void save(event)}>
          <FormGrid columns={1}>
            <Field label="数据集名称" htmlFor="dataset-name" required>
              <input id="dataset-name" name="name" className="input" defaultValue={editing?.name ?? ""} maxLength={128} required autoFocus />
            </Field>
            <Field label="描述" htmlFor="dataset-description" hint="可选，最多 512 字符。">
              <textarea id="dataset-description" name="description" className="textarea" defaultValue={editing?.description ?? ""} maxLength={512} />
            </Field>
          </FormGrid>
          {formError ? <p className="mt-3 rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">{formError}</p> : null}
          <FormActions><span /></FormActions>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleting)}
        onClose={() => setDeleting(null)}
        onConfirm={() => void remove()}
        title="删除数据集"
        confirmLabel="软删除"
        danger
        busy={busy}
      >
        确认删除 <span className="font-semibold">{deleting?.name}</span>？后端执行软删除，已有评测任务与历史版本仍保留。
      </ConfirmDialog>
    </>
  );
}
