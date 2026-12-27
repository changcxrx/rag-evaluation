import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, FileBarChart2, Play, RefreshCw, Square } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate, formatMs, formatPercent, metricLabel, runName, percentiles, shortId, statusLabel } from "../lib/format";
import type { CaseSummary, Dataset, MetricResult, MetricSummary, Page, RunDetail, RunProgress, ScoringStatus, Target } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { CaseDetailDrawer } from "../components/CaseDetailDrawer";
import { DataTable, type Column } from "../ui/DataTable";
import { ConfirmDialog } from "../ui/Modal";
import { ErrorState, KeyValue, LoadingState, MetricValue, PageHeader, Pagination, StatusBadge, Tabs } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

type Tab = "overview" | "cases" | "metrics" | "evidence";

async function readPages<T>(path: string) {
  const read = (page: number) => api<Page<T>>(`${path}?page=${page}&page_size=200`);
  const first = await read(1);
  const rows = first.items;
  for (let page = 2; page <= first.pages; page++) {
    const result = await read(page);
    rows.push(...result.items);
  }
  return rows;
}

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const { notify } = useToast();
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "overview");
  const [caseId, setCaseId] = useState<string | null>(params.get("case"));
  const [filter, setFilter] = useState(params.get("filter") ?? "");
  const [metricName, setMetricName] = useState(params.get("metric") ?? "");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [confirm, setConfirm] = useState<"cancel" | "dispatch" | null>(null);
  const [busy, setBusy] = useState(false);

  const { data, loading, error, reload } = useApiData(async () => {
    const path = "/v1/runs/" + runId;
    const [run, progress, scoring, summary] = await Promise.all([
      api<RunDetail>(path),
      api<RunProgress>(path + "/progress"),
      api<ScoringStatus>(path + "/scoring"),
      api<MetricSummary>(path + "/metrics/summary"),
    ]);
    return { run, progress, scoring, summary };
  }, [runId]);

  const status = data?.run.status;
  const scoring = data?.scoring;
  const active = status && (["pending","queued","running","cancel_requested"].includes(status)
    || (["partial","completed"].includes(status) && scoring && scoring.expected_results > scoring.result_count
      && ["pending","running"].includes(scoring.scoring_status)));
  useEffect(() => {
    if (!active || loading || error) return;
    const timer = window.setTimeout(reload, 4000);
    return () => window.clearTimeout(timer);
  }, [active, loading, error, reload, data]);

  const resources = useApiData(async () => {
    const run = data?.run;
    if (!run) return null;
    const [dataset, target] = await Promise.all([
      api<Dataset>(`/v1/datasets/${run.dataset_id}`).catch(() => null),
      api<Target>(`/v1/targets/${run.target_id}`).catch(() => null),
    ]);
    return { dataset, target };
  }, [data?.run.dataset_id, data?.run.target_id]);

  const cases = useApiData(() => data ? readPages<CaseSummary>(`/v1/runs/${runId}/cases`) : Promise.resolve([]),
    [runId, data?.progress.finished_cases, data?.progress.running_cases]);
  const showCases = tab === "cases" || tab === "evidence";
  const metrics = useApiData(async () => {
    if (!showCases || !scoring?.result_count) return [];
    return readPages<MetricResult>(`/v1/runs/${runId}/metrics`);
  }, [runId, showCases, scoring?.result_count, scoring?.scoring_status]);

  const metricByCase = useMemo(() => {
    const map = new Map<string, MetricResult[]>();
    for (const metric of metrics.data ?? []) {
      if (metricName && metric.metric_name !== metricName) continue;
      const bucket = map.get(metric.case_id) ?? [];
      bucket.push(metric);
      map.set(metric.case_id, bucket);
    }
    return map;
  }, [metrics.data, metricName]);

  if (loading && !data) return <LoadingState label="加载评测任务" />;
  if (error || !data || !scoring) return <ErrorState message={error || "评测任务不存在"} onRetry={reload} />;
  const { run, progress, summary } = data;
  const { dataset, target } = resources.data ?? {};
  const latencies = (cases.data ?? []).filter(item => item.execution_status === "completed").map(item => item.latency_ms);
  const latency = percentiles(latencies);
  const needle = search.trim().toLowerCase();
  const matching = (cases.data ?? []).filter(item => {
    if (needle && ![item.case_id, item.question, item.actual_output, item.expected_output].some(value => value?.toLowerCase().includes(needle))) return false;
    const results = metricByCase.get(item.case_id) ?? [];
    switch (filter) {
      case "failed": return item.execution_status === "failed";
      case "low": return results.some(m => m.status === "completed" && m.passed === false);
      case "scoring_failed": return results.some(m => m.status === "scoring_failed");
      case "not_applicable": return results.some(m => m.status === "not_applicable");
      default: return true;
    }
  });
  const pages = Math.ceil(matching.length / 20);
  const current = Math.min(page, pages || 1);
  const switchFilter = (name: string, condition: string) => {
    setPage(1);
    setMetricName(name);
    setFilter(condition);
    const next = new URLSearchParams(params);
    if (name) next.set("metric", name); else next.delete("metric");
    if (condition) next.set("filter", condition); else next.delete("filter");
    if (!showCases) { next.set("tab","cases"); setTab("cases"); }
    setParams(next, { replace: true });
  };

  const runAction = async () => {
    if (!confirm) return;
    setBusy(true);
    try {
      await api<RunDetail>(`/v1/runs/${runId}/${confirm}`, { method: "POST" });
      notify("success", confirm === "cancel" ? "已请求取消任务" : "任务已重新派发");
      setConfirm(null);
      reload();
    } catch (err) {
      notify("error", errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const openCase = (id: string) => {
    setCaseId(id);
    const next = new URLSearchParams(params);
    next.set("tab", tab);
    next.set("case", id);
    setParams(next, { replace: true });
  };
  const closeCase = () => {
    setCaseId(null);
    const next = new URLSearchParams(params);
    next.delete("case");
    setParams(next, { replace: true });
  };

  const caseColumns: Column<CaseSummary>[] = [
    { key: "case", header: "用例 ID", render: (item) => <button type="button" className="mono text-accent hover:underline" onClick={() => openCase(item.case_id)}>{shortId(item.case_id, 18)}</button> },
    { key: "batch", header: "批次", render: (item) => <span className="mono text-muted">{item.batch_no}</span> },
    { key: "question", header: "问题", render: (item) => <span className="block min-w-[150px] max-w-[400px] truncate-2" title={item.question}>{item.question}</span> },
    { key: "execution", header: "执行状态", render: (item) => <StatusBadge status={item.execution_status} /> },
    {
      key: "scoring",
      header: metricName ? metricLabel(metricName) : "评分结果",
      render: (item) => {
        const items = metricByCase.get(item.case_id) ?? [];
        if (!items.length) return <span className="text-xs text-muted">—</span>;
        if (metricName) return <MetricValue value={items[0].score} status={items[0].status} />;
        const valid = items.filter(m => m.status === "completed");
        const low = valid.filter(m => m.passed === false).length;
        const failed = items.filter(m => m.status.endsWith("_failed")).length;
        return <span className="whitespace-nowrap text-xs text-muted">有效 {valid.length}/{items.length}
          {low > 0 && <span className="ml-2 text-warning">{low} 未通过</span>}
          {failed > 0 && <span className="ml-2 text-danger">{failed} 失败</span>}</span>;
      },
    },
    { key: "latency", header: "延迟", render: (item) => <span className="font-mono text-[11px]">{formatMs(item.latency_ms)}</span>, sortValue: (item) => item.latency_ms },
    { key: "go", header: "", render: (item) => <button type="button" className="btn btn-sm" onClick={() => openCase(item.case_id)}>查看</button> },
  ];

  const metricColumns: Column<MetricSummary["items"][number]>[] = [
    { key: "metric", header: "指标", render: (item) => <button type="button" className="font-medium text-accent hover:underline" onClick={() => switchFilter(item.metric_name, "")}>{metricLabel(item.metric_name)}</button>, sortValue: (item) => item.metric_name },
    { key: "mean", header: "均值", render: (item) => <MetricValue value={item.avg_score} />, sortValue: (item) => item.avg_score },
    { key: "scored", header: "已评分", render: (item) => <span className="tabular-nums">{item.scored} / {item.total}</span> },
    { key: "pass", header: "通过率", render: (item) => <span className="font-mono text-[11px]">{item.pass_rate === null ? "—" : formatPercent(item.pass_rate)}</span> },
    { key: "na", header: "不适用", render: (item) => <span className={item.not_applicable ? "text-warning" : "text-muted"}>{item.not_applicable}</span> },
    { key: "failed", header: "失败", render: (item) => <span className={item.scoring_failed + item.execution_failed ? "text-danger" : "text-muted"}>{item.scoring_failed + item.execution_failed}</span> },
    { key: "version", header: "规则", render: (item) => <span className="mono text-[11px] text-muted">{item.rule_version}</span> },
  ];

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/runs" className="inline-flex items-center gap-1 hover:text-accent"><ArrowLeft size={12} /> 评测任务</Link>}
        title={<span className="flex flex-wrap items-center gap-2">评测任务 <span className="mono text-[15px]">{runName(run.created_at)}</span><StatusBadge status={run.status} /></span>}
        description={`${dataset?.name ?? "名称不可用"} · ${target?.name ?? "名称不可用"} · 会话 ${shortId(run.chat_id, 12)}`}
        actions={
          <>
            {["pending", "queued", "running"].includes(run.status) ? <button type="button" className="btn" onClick={() => setConfirm("cancel")}><Square size={13} /> 取消</button> : null}
            {["pending", "queued"].includes(run.status) ? <button type="button" className="btn" onClick={() => setConfirm("dispatch")}><Play size={13} /> 派发</button> : null}
            <button type="button" className="btn" onClick={() => { reload(); cases.reload(); metrics.reload(); }}><RefreshCw size={13} /> 刷新</button>
            <Link className="btn btn-primary" to={`/runs/${run.run_id}/report`}><FileBarChart2 size={14} /> 查看报告</Link>
          </>
        }
      />

      <div className="mb-5 grid gap-4 sm:grid-cols-2">
        <div className="card p-4">
          <div className="flex items-center justify-between text-sm"><strong>用例执行</strong><StatusBadge status={run.status}/></div>
          <div className="my-3 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full bg-accent" style={{width:formatPercent(progress.progress)}}/></div>
          <div className="flex justify-between text-xs text-muted"><span>已结束 {progress.finished_cases} / {run.total_cases}</span>
            {run.failed_cases > 0 && <button className="text-danger hover:underline" onClick={()=>switchFilter("", "failed")}>{run.failed_cases} 个失败用例</button>}</div>
        </div>
        <div className="card p-4">
          <div className="flex items-center justify-between text-sm"><strong>指标评分</strong>
            {scoring.expected_results && !["failed","canceled"].includes(run.status) ? <StatusBadge status={scoring.scoring_status}/> : <span className="text-xs text-muted">未安排评分</span>}</div>
          <div className="my-3 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full bg-emerald-500" style={{width:formatPercent(scoring.result_count / (scoring.expected_results || 1))}}/></div>
          <div className="flex flex-wrap justify-between gap-1 text-xs text-muted"><span>已有结果 {scoring.result_count} / {scoring.expected_results} · 有效 {scoring.completed}</span>
            <button className="text-accent hover:underline" onClick={()=>switchFilter("", "low")}>查看未通过用例</button></div>
        </div>
      </div>
      {cases.error && <ErrorState message={cases.error} onRetry={cases.reload}/>}
      <div className="card overflow-hidden">
        <Tabs value={tab} onChange={(value) => { setTab(value); const next = new URLSearchParams(params); next.set("tab", value); next.delete("case"); setParams(next, { replace: true }); }}
          tabs={[{ value: "overview", label: "概览" }, { value: "cases", label: "用例" }, { value: "metrics", label: "指标" }, { value: "evidence", label: "日志与证据" }]}
          counts={{ cases: run.total_cases }} />
        {tab === "overview" ? (
          <div className="p-5">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
              <MiniStat label="总用例" value={run.total_cases} />
              <MiniStat label="执行成功" value={run.successful_cases} tone="text-success" />
              <MiniStat label="失败" value={progress.failed_cases} tone={progress.failed_cases ? "text-danger" : ""} />
              <MiniStat label="运行 / 等待" value={`${progress.running_cases} / ${progress.pending_cases}`} />
              <MiniStat label="完成度" value={formatPercent(progress.progress, 1)} />
              <MiniStat label="平均延迟" value={formatMs(latencies.length ? latencies.reduce((a, b) => a + b, 0) / latencies.length : null)} />
            </div>
            <div className="mt-6 grid gap-6 lg:grid-cols-2">
              <div>
                <h3 className="section-title mb-2">执行统计</h3>
                <dl className="grid grid-cols-2 gap-x-6">
                  <KeyValue label="任务 ID" mono>{run.run_id}</KeyValue>
                  <KeyValue label="适配器">{run.adapter_name}</KeyValue>
                  <KeyValue label="开始时间">{formatDate(run.started_at)}</KeyValue>
                  <KeyValue label="结束时间">{formatDate(run.finished_at)}</KeyValue>
                  <KeyValue label="P50">{formatMs(latency.p50)}</KeyValue>
                  <KeyValue label="P95">{formatMs(latency.p95)}</KeyValue>
                  <KeyValue label="P99">{formatMs(latency.p99)}</KeyValue>
                  <KeyValue label="评分状态">{statusLabel(scoring.scoring_status)}</KeyValue>
                  <KeyValue label="有效分数 / 预期结果">{`${scoring.completed} / ${scoring.expected_results}`}</KeyValue>
                  <KeyValue label="不适用 / 失败">{`${scoring.not_applicable} / ${scoring.scoring_failed + scoring.execution_failed}`}</KeyValue>
                </dl>
                {run.error ? <p className="mt-3 rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">{run.error}</p> : null}
              </div>
              <div>
                <h3 className="section-title mb-2">批次</h3>
                <div className="overflow-x-auto rounded-md border border-line">
                  <table className="data-table"><thead><tr><th>批次</th><th>用例</th><th>状态</th><th>尝试</th><th>结束时间</th></tr></thead>
                    <tbody>{run.batches.map((batch) => <tr key={batch.batch_id}><td className="mono">#{batch.batch_no}</td><td>{batch.case_ids.length}</td><td><StatusBadge status={batch.status} /></td><td className="mono">{batch.attempt}</td><td className="text-xs text-muted">{formatDate(batch.finished_at)}</td></tr>)}</tbody>
                  </table>
                  {!run.batches.length ? <p className="px-3 py-6 text-center text-xs text-muted">暂无批次</p> : null}
                </div>
              </div>
            </div>
            <div className="mt-6">
              <h3 className="section-title mb-2">快照</h3>
              {run.snapshot ? <dl className="grid gap-x-6 sm:grid-cols-2 lg:grid-cols-3"><KeyValue label="目标快照" mono>{run.snapshot.snapshot_id}</KeyValue><KeyValue label="产品版本">{run.snapshot.product_version ?? "—"}</KeyValue><KeyValue label="契约版本">{run.snapshot.api_contract_version ?? "—"}</KeyValue><KeyValue label="助手">{run.snapshot.assistant_name ?? "—"}</KeyValue><KeyValue label="Prompt 哈希" mono>{shortId(run.snapshot.prompt_hash, 18)}</KeyValue><KeyValue label="快照状态"><StatusBadge status={run.snapshot.snapshot_status} /></KeyValue></dl> : <p className="text-xs text-muted">无快照</p>}
            </div>
          </div>
        ) : null}
        {showCases && <div>
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
            <input className="input min-w-[150px] flex-1" aria-label="搜索用例" placeholder="搜索问题、答案或用例 ID" value={search} onChange={e => { setSearch(e.target.value); setPage(1); }}/>
            <select className="input w-auto max-w-full" aria-label="指标筛选" value={metricName} onChange={e => switchFilter(e.target.value, filter)}>
              <option value="">全部指标</option>
              {run.metric_names.map(name => <option key={name} value={name}>{metricLabel(name)}</option>)}
            </select>
            <select className="input w-auto" aria-label="用例筛选" value={filter} onChange={e => switchFilter(metricName, e.target.value)}>
              <option value="">全部用例</option><option value="low">指标未通过</option>
              <option value="failed">执行失败</option><option value="scoring_failed">评分失败</option><option value="not_applicable">不适用</option>
            </select>
            <button className="btn btn-ghost" onClick={() => { setSearch(""); switchFilter("", ""); }}>重置</button>
          </div>
          {tab === "evidence" && <p className="px-4 py-3 text-xs text-muted">选择用例查看检索片段、排序证据及评分理由。</p>}
          {metrics.error ? <ErrorState message={metrics.error} onRetry={metrics.reload}/> :
            <DataTable rows={matching.slice((current-1)*20, current*20)} columns={caseColumns}
              loading={(!cases.data && cases.loading) || (metrics.loading && !metrics.data?.length)}
              rowKey={item => item.case_id} emptyTitle="没有符合条件的用例"
              footer={<Pagination page={current} pages={pages} total={matching.length} onChange={setPage}/>}/>}
        </div>}
        {tab === "metrics" ? <DataTable rows={summary.items} columns={metricColumns} rowKey={(item) => item.metric_name} emptyTitle="暂无指标结果" emptyDescription="评分尚未开始或没有指标。" /> : null}
      </div>

      <CaseDetailDrawer runId={run.run_id} caseId={caseId} onClose={closeCase} />
      <ConfirmDialog open={Boolean(confirm)} onClose={() => setConfirm(null)} onConfirm={() => void runAction()} title={confirm === "cancel" ? "取消评测任务" : "重新派发任务"} confirmLabel={confirm === "cancel" ? "请求取消" : "派发"} danger={confirm === "cancel"} busy={busy}>
        {confirm === "cancel" ? "将向执行队列发送取消请求；已完成用例的结果会保留。" : "仅对尚未派发的任务重新进入执行队列。"}
      </ConfirmDialog>
    </>
  );
}

function MiniStat({ label, value, tone = "" }: { label: string; value: string | number; tone?: string }) {
  return <div className="stat"><p className="stat-label">{label}</p><p className={`stat-value text-base ${tone}`}>{value}</p></div>;
}
