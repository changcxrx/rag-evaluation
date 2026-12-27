import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { GitCompareArrows, Plus } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate, runName, shortId, statusLabel } from "../lib/format";
import type { ComparisonListItem, Page, Run } from "../lib/types";
import { resourceNames } from "../lib/resourceNames";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { Field, FormActions, FormGrid } from "../ui/Form";
import { Modal } from "../ui/Modal";
import { ErrorState, PageHeader, Pagination, Section, StatusBadge } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

export function ComparisonsPage() {
  const { notify } = useToast();
  const [page, setPage] = useState(1);
  const [params, setParams] = useSearchParams();
  const [createOpen, setCreateOpen] = useState(params.has("baseline"));
  const [name, setName] = useState("");
  const [baseline, setBaseline] = useState(params.get("baseline") ?? "");
  const [candidate, setCandidate] = useState(params.get("candidate") ?? "");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");

  const list = useApiData(async () => {
    const result = await api<Page<ComparisonListItem>>(`/v1/comparisons?page=${page}&page_size=20`);
    const ids = [...new Set(result.items.flatMap((item) => [item.baseline_run_id, item.candidate_run_id]))];
    const names = new Map(await Promise.all(ids.map(async (id) => [id, await api<Run>(`/v1/runs/${id}`).then((run) => runName(run.created_at)).catch(() => "名称不可用")] as const)));
    return { ...result, names };
  }, [page]);
  const runs = useApiData(async () => {
    if (!createOpen) return null;
    const page = await api<Page<Run>>("/v1/runs?page=1&page_size=100");
    const missing = [...new Set([baseline, candidate])].filter(id => /^[0-9a-f]{32}$/.test(id) && !page.items.some(run=>run.run_id===id));
    for (const id of missing) page.items.push(await api<Run>("/v1/runs/" + id));
    return { page, ...await resourceNames(page.items) };
  }, [createOpen]);

  const openCreate = () => {
    setFormError("");
    setName("");
    setBaseline("");
    setCandidate("");
    setCreateOpen(true);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setFormError("");
    try {
      const result = await api<{ comparison_id: string }>("/v1/runs/compare", {
        method: "POST",
        body: JSON.stringify({ baseline_run_id: baseline, candidate_run_id: candidate, comparison_name: name.trim() }),
      });
      notify("success", "对比报告已创建");
      setCreateOpen(false);
      list.reload();
      window.location.assign(`/comparisons/${result.comparison_id}`);
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const columns: Column<ComparisonListItem>[] = [
    {
      key: "name",
      header: "对比名称",
      render: (item) => <Link to={`/comparisons/${item.comparison_id}`} className="block font-medium text-accent hover:underline">{item.comparison_name}<span className="mono mt-0.5 block text-[10px] font-normal text-muted">{shortId(item.comparison_id)}</span></Link>,
      sortValue: (item) => item.comparison_name,
    },
    { key: "baseline", header: "基线", render: (item) => <span className="mono">{list.data?.names.get(item.baseline_run_id) ?? "名称不可用"}</span> },
    { key: "candidate", header: "候选", render: (item) => <span className="mono">{list.data?.names.get(item.candidate_run_id) ?? "名称不可用"}</span> },
    { key: "dataset", header: "数据集", render: (item) => <span className="block max-w-[220px] truncate">{String(item.summary?.baseline?.dataset?.dataset_name ?? "—")}</span> },
    { key: "count", header: "用例数", render: (item) => <span className="tabular-nums">{String(item.compatibility?.common_case_count ?? "—")}</span>, sortValue: (item) => item.compatibility?.common_case_count },
    { key: "status", header: "状态", render: (item) => <StatusBadge status={item.status} /> },
    { key: "created", header: "创建时间", render: (item) => <span className="text-muted">{formatDate(item.created_at)}</span>, sortValue: (item) => item.created_at },
  ];

  const runOptions = runs.data?.page.items ?? [];
  const baselineRun = runOptions.find((run) => run.run_id === baseline);
  const candidateRun = runOptions.find((run) => run.run_id === candidate);
  const compatible = runOptions.filter(run => baselineRun && run.run_id !== baseline
    && run.dataset_id === baselineRun.dataset_id && run.version_id === baselineRun.version_id);
  const ready = !runs.loading && !runs.error && compatible.some(run => run.run_id === candidate);
  const optionLabel = (run: Run) => [runName(run.created_at), runs.data?.targetNames.get(run.target_id),
    runs.data?.datasetNames.get(run.dataset_id), statusLabel(run.status)].join(" · ");

  return (
    <>
      <PageHeader title="版本对比" eyebrow="评测 / 对比"
        description="选择同一数据集版本的两次评测，逐题查看答案和指标变化。"
        actions={<button type="button" className="btn btn-primary" onClick={openCreate}><Plus size={14} /> 新建对比</button>} />
      <Section>
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <div className="flex items-center gap-2 text-xs text-muted"><GitCompareArrows size={14} /> 历史对比报告</div>
          <span className="text-xs text-muted">共 {list.data?.total ?? 0} 条</span>
        </div>
        {list.error ? <ErrorState message={list.error} onRetry={list.reload} /> : (
          <DataTable rows={list.data?.items ?? []} columns={columns} rowKey={(item) => item.comparison_id} loading={list.loading}
            emptyTitle="暂无对比" emptyDescription="选择两个同一数据集版本的评测任务创建对比。"
            emptyAction={<button type="button" className="btn btn-primary btn-sm" onClick={openCreate}>创建对比</button>}
            footer={list.data ? <Pagination page={list.data.page} pages={list.data.pages} total={list.data.total} onChange={setPage} /> : null} />
        )}
      </Section>

      <Modal open={createOpen} onClose={() => { setCreateOpen(false); setParams({}, { replace: true }); }} title="新建对比" description="基线与候选必须使用同一数据集版本。" size="lg"
        footer={<><button type="button" className="btn" onClick={() => { setCreateOpen(false); setParams({}, { replace: true }); }}>取消</button><button type="submit" form="comparison-form" className="btn btn-primary" disabled={busy || !ready}>{busy ? "创建中…" : "创建对比"}</button></>}>
        <form id="comparison-form" className="space-y-4" onSubmit={(event) => void submit(event)}>
          <FormGrid columns={1}>
            <Field label="对比名称" required><input className="input" value={name} onChange={(event) => setName(event.target.value)} required maxLength={255} placeholder="例如：提示词第二版" /></Field>
            <Field label="基线任务" required>
              <select className="input" value={baseline} onChange={(event) => { setBaseline(event.target.value); setCandidate(""); }} required>
                <option value="">选择基线任务</option>
                {runOptions.map((run) => <option key={run.run_id} value={run.run_id}>{optionLabel(run)}</option>)}
              </select>
            </Field>
            <Field label="候选任务" required>
              <select className="input" value={candidate} disabled={!baseline || !compatible.length} onChange={(event) => setCandidate(event.target.value)} required>
                <option value="">选择候选任务</option>
                {compatible.map((run) => <option key={run.run_id} value={run.run_id}>{optionLabel(run)}</option>)}
              </select>
            </Field>
          </FormGrid>
          {runs.error && <ErrorState message={runs.error} onRetry={runs.reload}/>}
          {baselineRun && !runs.loading && <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
            <span>{compatible.length ? `同一数据集版本有 ${compatible.length} 个候选任务` : "当前列表中没有同版本的其他任务"}</span>
            {ready && <button type="button" className="btn btn-sm" onClick={() => { setBaseline(candidate); setCandidate(baseline); }}>交换基线与候选</button>}
          </div>}
          {baselineRun || candidateRun ? (
            <div className="grid gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-2">
              <div className="bg-surface p-3 text-xs"><p className="text-muted">基线</p><p className="mono mt-1">{runName(baselineRun?.created_at)}</p><p className="mt-1 text-muted">数据集 {runs.data?.datasetNames.get(baselineRun?.dataset_id ?? "") ?? "名称不可用"} · 版本 {shortId(baselineRun?.version_id)}</p></div>
              <div className="bg-surface p-3 text-xs"><p className="text-muted">候选</p><p className="mono mt-1">{runName(candidateRun?.created_at)}</p><p className="mt-1 text-muted">数据集 {runs.data?.datasetNames.get(candidateRun?.dataset_id ?? "") ?? "名称不可用"} · 版本 {shortId(candidateRun?.version_id)}</p></div>
            </div>
          ) : null}
          {formError ? <p className="rounded-md border border-danger/25 bg-danger-soft px-3 py-2 text-xs text-danger">{formError}</p> : null}
          <FormActions><span /></FormActions>
        </form>
      </Modal>
    </>
  );
}
