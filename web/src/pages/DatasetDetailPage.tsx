import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Database, FileUp, RefreshCw } from "lucide-react";

import { ApiError, api, errorMessage } from "../lib/api";
import { formatDate, formatNumber, shortId } from "../lib/format";
import type { Dataset, DatasetSample, DatasetVersion, Page } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { DetailDrawer } from "../ui/DetailDrawer";
import { Field } from "../ui/Form";
import { JsonViewer } from "../ui/JsonViewer";
import {
  ErrorState,
  KeyValue,
  LoadingState,
  PageHeader,
  Pagination,
  StatusBadge,
  Tabs,
} from "../ui/Primitives";
import { useToast } from "../ui/Toast";

type DetailTab = "overview" | "versions" | "samples" | "import";

export function DatasetDetailPage() {
  const { datasetId = "" } = useParams();
  const { notify } = useToast();
  const [tab, setTab] = useState<DetailTab>("overview");
  const [versionId, setVersionId] = useState("");
  const [samplePage, setSamplePage] = useState(1);
  const [selectedSample, setSelectedSample] = useState<DatasetSample | null>(null);
  const [importResult, setImportResult] = useState<DatasetVersion | null>(null);
  const [importErrors, setImportErrors] = useState<{ line: number; field: string; reason: string }[]>([]);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState("");

  const { data, loading, error, reload } = useApiData(async () => {
    const [dataset, versions] = await Promise.all([
      api<Dataset>(`/v1/datasets/${datasetId}`),
      api<Page<DatasetVersion>>(`/v1/datasets/${datasetId}/versions?page=1&page_size=100`),
    ]);
    return { dataset, versions };
  }, [datasetId]);

  useEffect(() => {
    if (!versionId && data?.versions.items.length) {
      setVersionId(data.dataset.latest_version_id ?? data.versions.items[0].version_id);
    }
  }, [data, versionId]);

  const samples = useApiData(
    () => versionId
      ? api<Page<DatasetSample>>(`/v1/datasets/${datasetId}/versions/${versionId}/samples?page=${samplePage}&page_size=20`)
      : Promise.resolve(null),
    [datasetId, versionId, samplePage],
  );

  const selectedVersion = useMemo(
    () => data?.versions.items.find((item) => item.version_id === versionId) ?? null,
    [data, versionId],
  );

  if (loading && !data) return <LoadingState label="加载数据集" />;
  if (error || !data) return <ErrorState message={error || "数据集不存在"} onRetry={reload} />;

  const { dataset, versions } = data;

  const upload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const file = form.get("file");
    if (!(file instanceof File) || !file.size) {
      setImportError("请选择 JSONL、JSON 或 CSV 文件");
      return;
    }
    setImporting(true);
    setImportError("");
    setImportErrors([]);
    setImportResult(null);
    const body = new FormData();
    body.append("file", file);
    const comment = String(form.get("comment") ?? "").trim();
    if (comment) body.append("comment", comment);
    try {
      const result = await api<DatasetVersion>(`/v1/datasets/${datasetId}/versions`, { method: "POST", body });
      setImportResult(result);
      notify("success", `已导入版本 v${result.version_no}`);
      setVersionId(result.version_id);
      reload();
    } catch (err) {
      setImportError(errorMessage(err));
      if (err instanceof ApiError && err.detail && typeof err.detail === "object") {
        const errors = (err.detail as { errors?: { line: number; field: string; reason: string }[] }).errors;
        if (Array.isArray(errors)) setImportErrors(errors);
      }
    } finally {
      setImporting(false);
    }
  };

  const versionColumns: Column<DatasetVersion>[] = [
    { key: "version", header: "版本", render: (item) => <span className="mono">v{item.version_no}</span>, sortValue: (item) => item.version_no },
    { key: "file", header: "文件", render: (item) => <span className="block max-w-[240px] truncate mono">{item.file_name}</span> },
    { key: "format", header: "格式", render: (item) => <span className="uppercase text-muted">{item.file_format}</span> },
    { key: "cases", header: "用例数", render: (item) => <span className="tabular-nums">{item.valid_rows}</span>, sortValue: (item) => item.valid_rows },
    { key: "invalid", header: "无效行", render: (item) => <span className={item.invalid_rows ? "text-danger" : "text-muted"}>{item.invalid_rows}</span> },
    { key: "status", header: "导入状态", render: (item) => <StatusBadge status={item.import_status} /> },
    { key: "hash", header: "内容哈希", render: (item) => <span className="mono text-muted" title={item.dataset_hash ?? ""}>{shortId(item.dataset_hash, 18)}</span> },
    { key: "created", header: "创建时间", render: (item) => <span className="text-muted">{formatDate(item.created_at)}</span>, sortValue: (item) => item.created_at },
    {
      key: "action",
      header: "",
      render: (item) => (
        <div className="flex justify-end gap-1">
          <button type="button" className="btn btn-sm" onClick={() => { setVersionId(item.version_id); setSamplePage(1); setTab("samples"); }}>样本</button>
          <Link className="btn btn-sm" to={`/runs/new?datasetId=${dataset.dataset_id}&versionId=${item.version_id}`}>使用</Link>
        </div>
      ),
    },
  ];

  const sampleColumns: Column<DatasetSample>[] = [
    { key: "seq", header: "#", render: (item) => <span className="mono text-muted">{item.seq}</span>, sortValue: (item) => item.seq },
    { key: "sample", header: "样本 ID", render: (item) => <span className="mono">{shortId(item.sample_id, 18)}</span> },
    { key: "question", header: "问题", render: (item) => <span className="block max-w-[520px] truncate">{item.input}</span> },
    { key: "reference", header: "参考答案", render: (item) => <span className="block max-w-[380px] truncate text-muted">{item.expected_output || "—"}</span> },
    { key: "tags", header: "标签", render: (item) => <span className="text-muted">{String(item.additional_metadata?.tags ?? "—")}</span> },
  ];

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/datasets" className="inline-flex items-center gap-1 hover:text-accent"><ArrowLeft size={12} /> 数据集</Link>}
        title={<span className="flex items-center gap-2"><Database size={18} className="text-muted" />{dataset.name}</span>}
        description={dataset.description || "未填写描述"}
        actions={
          <>
            <button type="button" className="btn" onClick={() => setTab("import")}><FileUp size={14} /> 导入</button>
            <button type="button" className="btn" onClick={reload}><RefreshCw size={14} /> 刷新</button>
          </>
        }
      />

      <div className="card overflow-hidden">
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "overview", label: "概览" },
            { value: "versions", label: "版本" },
            { value: "samples", label: "样本" },
            { value: "import", label: "导入" },
          ]}
          counts={{ versions: dataset.version_count, samples: dataset.sample_count }}
        />
        {tab === "overview" ? (
          <div className="grid gap-6 p-5 lg:grid-cols-[1.4fr_1fr]">
            <div>
              <h3 className="section-title mb-2">基本信息</h3>
              <dl className="grid grid-cols-2 gap-x-6">
                <KeyValue label="数据集 ID" mono>{dataset.dataset_id}</KeyValue>
                <KeyValue label="最新版本" mono>v{dataset.latest_version_no}</KeyValue>
                <KeyValue label="样本数">{formatNumber(dataset.sample_count)}</KeyValue>
                <KeyValue label="版本数">{formatNumber(dataset.version_count)}</KeyValue>
                <KeyValue label="创建时间">{formatDate(dataset.created_at)}</KeyValue>
                <KeyValue label="更新时间">{formatDate(dataset.updated_at)}</KeyValue>
              </dl>
              <div className="mt-4">
                <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted">内容哈希</p>
                <p className="mono break-all rounded-md border border-line bg-[#f6f8fa] px-3 py-2 text-[11px]">{dataset.dataset_hash || "—"}</p>
              </div>
            </div>
            <div className="rounded-md border border-line bg-[#f6f8fa] p-4">
              <h3 className="section-title">版本策略</h3>
              <p className="mt-2 text-xs leading-6 text-muted">
                每次上传都会创建新的数据集版本；历史版本与样本保持只读。删除数据集为软删除，不覆盖已有评测任务的快照。
              </p>
              <div className="mt-4 grid grid-cols-2 gap-2">
                <Link to={`/runs/new?datasetId=${dataset.dataset_id}&versionId=${versionId}`} className="btn btn-sm">用此版本创建评测</Link>
                <button type="button" className="btn btn-sm" onClick={() => setTab("versions")}>查看版本</button>
              </div>
            </div>
          </div>
        ) : null}
        {tab === "versions" ? (
          <DataTable rows={versions.items} columns={versionColumns} rowKey={(item) => item.version_id} emptyTitle="暂无版本" emptyDescription="上传样本文件后会生成版本。" />
        ) : null}
        {tab === "samples" ? (
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
              <div className="flex items-center gap-2 text-xs text-muted">
                <span>版本</span>
                <select className="input h-8 w-44" value={versionId} onChange={(event) => { setVersionId(event.target.value); setSamplePage(1); }}>
                  {versions.items.map((item) => <option key={item.version_id} value={item.version_id}>v{item.version_no} · {item.valid_rows} 条</option>)}
                </select>
                {selectedVersion ? <span className="mono">{shortId(selectedVersion.version_id)}</span> : null}
              </div>
              <span className="text-xs text-muted">共 {samples.data?.total ?? selectedVersion?.valid_rows ?? 0} 条</span>
            </div>
            {samples.error ? <ErrorState message={samples.error} onRetry={samples.reload} /> : (
              <DataTable
                rows={samples.data?.items ?? []}
                columns={sampleColumns}
                rowKey={(item) => item.sample_id}
                loading={samples.loading}
                emptyTitle="暂无样本"
                onRowClick={setSelectedSample}
                footer={samples.data ? <Pagination page={samples.data.page} pages={samples.data.pages} total={samples.data.total} onChange={setSamplePage} /> : null}
              />
            )}
          </div>
        ) : null}
        {tab === "import" ? (
          <div className="grid gap-5 p-5 lg:grid-cols-[minmax(0,420px)_1fr]">
            <form onSubmit={(event) => void upload(event)} className="space-y-4">
              <Field label="数据集文件" htmlFor="dataset-file" required hint="支持 .jsonl、.json、.csv；文件将解析为真实数据集版本。">
                <input id="dataset-file" name="file" type="file" accept=".jsonl,.ndjson,.json,.csv" className="block w-full rounded-md border border-line bg-surface px-3 py-2 text-[13px]" required />
              </Field>
              <Field label="备注" htmlFor="dataset-comment">
                <input id="dataset-comment" name="comment" className="input" maxLength={512} placeholder="可选版本说明" />
              </Field>
              <button type="submit" className="btn btn-primary" disabled={importing}><FileUp size={14} />{importing ? "导入中…" : "导入版本"}</button>
              {importError ? <p className="rounded-md border border-danger/25 bg-danger-soft px-3 py-2 text-xs leading-5 text-danger">{importError}</p> : null}
            </form>
            <div>
              {importResult ? (
                <div className="rounded-md border border-success/25 bg-success-soft p-4">
                  <p className="text-[13px] font-semibold text-success">导入完成 · v{importResult.version_no}</p>
                  <dl className="mt-2 grid grid-cols-2 gap-2 text-xs text-ink">
                    <div><dt className="text-muted">导入状态</dt><dd className="mt-0.5">{importResult.import_status}</dd></div>
                    <div><dt className="text-muted">有效 / 无效</dt><dd className="mt-0.5">{importResult.valid_rows} / {importResult.invalid_rows}</dd></div>
                    <div><dt className="text-muted">警告</dt><dd className="mt-0.5">{importResult.warning_count}</dd></div>
                    <div><dt className="text-muted">文件</dt><dd className="mt-0.5 truncate">{importResult.file_name}</dd></div>
                    <div className="col-span-2"><dt className="text-muted">内容哈希</dt><dd className="mono mt-0.5 break-all">{importResult.dataset_hash || "—"}</dd></div>
                  </dl>
                </div>
              ) : (
                <div className="rounded-md border border-line bg-[#f6f8fa] p-4 text-xs leading-6 text-muted">
                  <p className="font-semibold text-ink">导入结果</p>
                  <p>成功后显示版本号、有效/无效行数、内容哈希；失败时后端返回具体行号、字段和原因。</p>
                </div>
              )}
              {importErrors.length ? (
                <div className="mt-3 overflow-hidden rounded-md border border-danger/25">
                  <table className="data-table"><thead><tr><th>行号</th><th>字段</th><th>原因</th></tr></thead>
                    <tbody>{importErrors.map((item, index) => <tr key={`${item.line}-${index}`}><td className="mono">{item.line}</td><td className="mono">{item.field}</td><td>{item.reason}</td></tr>)}</tbody>
                  </table>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      <DetailDrawer open={Boolean(selectedSample)} onClose={() => setSelectedSample(null)} title={selectedSample ? `样本 ${selectedSample.sample_id}` : ""} subtitle={selectedSample ? `序号 #${selectedSample.seq}` : undefined}>
        {selectedSample ? (
          <div className="space-y-4">
            <div><p className="label">问题</p><p className="whitespace-pre-wrap text-[13px] leading-6">{selectedSample.input}</p></div>
            <div><p className="label">参考答案</p><p className="whitespace-pre-wrap text-[13px] leading-6 text-muted">{selectedSample.expected_output || "—"}</p></div>
            <div><p className="label">上下文</p><JsonViewer value={selectedSample.context} title="参考上下文" collapsed={false} /></div>
            <div><p className="label">附加元数据</p><JsonViewer value={selectedSample.additional_metadata} title="元数据" collapsed={false} /></div>
            {selectedSample.warnings?.length ? <div><p className="label">警告</p><JsonViewer value={selectedSample.warnings} title="警告" collapsed={false} /></div> : null}
          </div>
        ) : null}
      </DetailDrawer>
    </>
  );
}
