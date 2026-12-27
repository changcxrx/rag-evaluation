import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Download, FileBarChart2, RefreshCw } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ApiError, api, downloadFile, errorMessage } from "../lib/api";
import { formatDate, formatMs, formatPercent, formatScore, metricLabel, runName, shortId, statusLabel } from "../lib/format";
import type { ReportVersion, Run, RunReport } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { CaseDetailDrawer } from "../components/CaseDetailDrawer";
import { DataTable, type Column } from "../ui/DataTable";
import { JsonViewer } from "../ui/JsonViewer";
import { EmptyState, ErrorState, KeyValue, LoadingState, MetricValue, PageHeader, Pagination, Section, StatusBadge, Tabs } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

type Tab = "overview" | "metrics" | "low" | "retrieval" | "versions";
const BUCKET_COLORS = ["#cf222e", "#bc4c00", "#9a6700", "#1a7f37", "#0969da"];

export function RunReportPage() {
  const { runId = "" } = useParams();
  const { notify } = useToast();
  const [tab, setTab] = useState<Tab>("overview");
  const [reportId, setReportId] = useState("");
  const [metricName, setMetricName] = useState("");
  const [lowPage, setLowPage] = useState(1);
  const [threshold, setThreshold] = useState(0.5);
  const [caseId, setCaseId] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);

  const base = useApiData(async () => {
    const [run, versions] = await Promise.all([
      api<Run>(`/v1/runs/${runId}`),
      api<{ run_id: string; items: ReportVersion[] }>(`/v1/runs/${runId}/report/versions`).catch(() => ({ run_id: runId, items: [] })),
    ]);
    return { run, versions };
  }, [runId]);

  useEffect(() => {
    if (base.data?.run.metric_names.length && !metricName) setMetricName(base.data.run.metric_names[0]);
  }, [base.data, metricName]);

  const report = useApiData(async () => {
    if (reportId) return api<RunReport>(`/v1/reports/${reportId}?include_cases=false`);
    try {
      return await api<RunReport>(`/v1/runs/${runId}/report?include_cases=false`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) return null;
      throw err;
    }
  }, [runId, reportId]);

  const low = useApiData(
    () => tab === "low" && metricName
      ? api<{ items: Record<string, any>[]; total: number; page: number; pages: number }>(`/v1/runs/${runId}/analysis/low-score?metric_name=${encodeURIComponent(metricName)}&threshold=${threshold}&page=${lowPage}&page_size=25`)
      : Promise.resolve(null),
    [runId, metricName, threshold, tab, lowPage],
  );

  const retrieval = useApiData(
    () => tab === "retrieval" ? api<Record<string, any>>(`/v1/runs/${runId}/analysis/retrieval`) : Promise.resolve(null),
    [runId, tab],
  );

  const generate = async () => {
    setGenerating(true);
    try {
      const result = await api<RunReport>(`/v1/runs/${runId}/report`, { method: "POST" });
      setReportId(result.report_id);
      notify("success", `报告 v${result.report_version} 已生成`);
      base.reload();
      report.reload();
    } catch (err) {
      notify("error", errorMessage(err));
    } finally {
      setGenerating(false);
    }
  };

  const exportFile = async (format: "json" | "html") => {
    if (!report.data) return;
    try {
      await downloadFile(`/v1/reports/${report.data.report_id}/export?format=${format}`, `report-${report.data.report_id}.${format}`);
      notify("success", `已导出 ${format.toUpperCase()}`);
    } catch (err) {
      notify("error", errorMessage(err));
    }
  };

  if (base.loading && !base.data) return <LoadingState label="加载报告" />;
  if (base.error || !base.data) return <ErrorState message={base.error || "评测任务不存在"} onRetry={base.reload} />;
  if (report.error) return <ErrorState message={report.error} onRetry={report.reload} />;
  if (report.loading && !report.data) return <LoadingState label="加载评测报告" />;
  const { run, versions: versionPage } = base.data;
  const data = report.data;
  const content = data?.report_content ?? {};
  const summary = content as Record<string, any>;
  const metrics = (summary.metrics ?? []) as Record<string, any>[];
  const execution = summary.execution ?? {};
  const distributionRows = metrics.map((item) => ({
    name: metricLabel(item.metric_name),
    "0–0.2": item.distribution?.buckets?.[0]?.count ?? 0,
    "0.2–0.4": item.distribution?.buckets?.[1]?.count ?? 0,
    "0.4–0.6": item.distribution?.buckets?.[2]?.count ?? 0,
    "0.6–0.8": item.distribution?.buckets?.[3]?.count ?? 0,
    "0.8–1.0": item.distribution?.buckets?.[4]?.count ?? 0,
  }));
  const metricColumns: Column<Record<string, any>>[] = [
    { key: "name", header: "指标", render: (item) => <button type="button" className="font-medium text-accent hover:underline" title="查看低分用例" onClick={() => { setMetricName(item.metric_name); setLowPage(1); setTab("low"); }}>{metricLabel(item.metric_name)}</button>, sortValue: (item) => item.metric_name },
    { key: "mean", header: "均值", render: (item) => <MetricValue value={item.mean} />, sortValue: (item) => item.mean },
    { key: "median", header: "中位数", render: (item) => <span className="font-mono text-[11px]">{formatScore(item.median)}</span> },
    { key: "min", header: "最小值", render: (item) => <span className="font-mono text-[11px]">{formatScore(item.min)}</span> },
    { key: "max", header: "最大值", render: (item) => <span className="font-mono text-[11px]">{formatScore(item.max)}</span> },
    { key: "std", header: "标准差", render: (item) => <span className="font-mono text-[11px]">{item.stddev === null ? "—" : Number(item.stddev).toFixed(3)}</span> },
    { key: "valid", header: "有效", render: (item) => <span className="tabular-nums">{item.scored_count}</span> },
    { key: "na", header: "不适用", render: (item) => <span className={item.not_applicable_count ? "text-warning" : "text-muted"}>{item.not_applicable_count}</span> },
    { key: "failed", header: "失败", render: (item) => <span className={item.scoring_failed_count + item.execution_failed_count ? "text-danger" : "text-muted"}>{item.scoring_failed_count + item.execution_failed_count}</span> },
  ];
  const lowColumns: Column<Record<string, any>>[] = [
    { key: "case", header: "用例", render: (item) => <span className="mono">{shortId(item.case_id, 18)}</span> },
    { key: "score", header: "分数", render: (item) => <MetricValue value={item.score} status={item.status} /> },
    { key: "question", header: "问题", render: (item) => <span className="block max-w-[420px] truncate">{item.question}</span> },
    { key: "reason", header: "原因", render: (item) => <span className="block max-w-[460px] truncate text-muted">{item.reason || "—"}</span> },
    { key: "open", header: "", render: (item) => <button type="button" className="btn btn-sm" onClick={() => setCaseId(item.case_id)}>查看</button> },
  ];
  const retrievalCases = (retrieval.data?.cases ?? []) as Record<string, any>[];

  return (
    <>
      <PageHeader
        eyebrow={<Link to={`/runs/${run.run_id}`} className="inline-flex items-center gap-1 hover:text-accent"><ArrowLeft size={12} /> 评测任务</Link>}
        title={<span className="flex items-center gap-2"><FileBarChart2 size={18} className="text-muted" />评测报告 <span className="mono text-[14px]">{runName(run.created_at)}</span></span>}
        description={`${content.dataset?.dataset_name ?? "数据集"} · ${content.target?.target_name ?? "评测目标"} · ${statusLabel(run.status)}`}
        actions={
          <>
            {data && <button type="button" className="btn" onClick={generate} disabled={generating}><RefreshCw size={14} />{generating ? "生成中…" : "重新生成报告"}</button>}
            <button type="button" className="btn" disabled={!data} onClick={() => void exportFile("json")}><Download size={14} /> JSON</button>
            <button type="button" className="btn" disabled={!data} onClick={() => void exportFile("html")}><Download size={14} /> HTML</button>
          </>
        }
      />

      {!data ? (
        <Section>
          <EmptyState title="尚未生成报告" description="报告只读取持久化的 Case 与指标结果，不重新执行 RAG 或评审模型。" action={<button type="button" className="btn btn-primary" onClick={generate} disabled={generating}>{generating ? "生成中…" : "生成首份报告"}</button>} />
        </Section>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
            <span>报告快照 v{data.report_version} · 生成于 {formatDate(data.generated_at)}</span>
            <span>低分分析与检索分析使用任务的最新结果</span>
            <Link className="text-accent hover:underline" to={`/runs/${run.run_id}?tab=metrics`}>查看当前指标</Link>
          </div>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="总用例" value={execution.total_cases ?? 0} />
            <Stat label="执行成功率" value={formatPercent(execution.success_rate)} />
            <Stat label="评分完成" value={data.summary?.overall?.scored_results ?? 0} tone="text-success" />
            <Stat label="不适用" value={metrics.reduce((sum, item) => sum + (item.not_applicable_count ?? 0), 0)} tone="text-warning" />
            <Stat label="评分失败" value={metrics.reduce((sum, item) => sum + (item.scoring_failed_count ?? 0) + (item.execution_failed_count ?? 0), 0)} tone="text-danger" />
            <Stat label="平均耗时" value={formatMs(execution.avg_ms)} />
          </div>
          <div className="card overflow-hidden">
            <Tabs value={tab} onChange={setTab} tabs={[
              { value: "overview", label: "总览" },
              { value: "metrics", label: "指标分析" },
              { value: "low", label: "低分分析" },
              { value: "retrieval", label: "检索分析" },
              { value: "versions", label: "报告版本" },
            ]} />
            {tab === "overview" ? (
              <div className="grid gap-6 p-5 lg:grid-cols-[1.35fr_1fr]">
                <div>
                  <h3 className="section-title mb-2">报告信息</h3>
                  <dl className="grid grid-cols-2 gap-x-6">
                    <KeyValue label="报告 ID" mono>{data.report_id}</KeyValue>
                    <KeyValue label="版本" mono>v{data.report_version}</KeyValue>
                    <KeyValue label="生成时间">{formatDate(data.generated_at)}</KeyValue>
                    <KeyValue label="报告状态"><StatusBadge status={data.report_status} /></KeyValue>
                    <KeyValue label="数据集" >{content.dataset?.dataset_name ?? "—"}</KeyValue>
                    <KeyValue label="数据集版本" >{content.dataset?.version_no ? `v${content.dataset.version_no}` : "—"}</KeyValue>
                    <KeyValue label="评测目标">{content.target?.target_name ?? "—"}</KeyValue>
                    <KeyValue label="评审模型">{content.judge_model?.name ?? "—"}</KeyValue>
                    <KeyValue label="内容哈希" mono>{shortId(data.content_hash, 22)}</KeyValue>
                    <KeyValue label="总体均值" >{formatScore(metrics.length ? data.summary?.overall?.overall_avg_score : null)}</KeyValue>
                  </dl>
                  <div className="mt-4 rounded-md border border-line bg-[#f6f8fa] p-3 text-[11px] leading-5 text-muted">
                    {content.overall?.average_scope ?? "Overall 均值按 completed 结果数加权，不代表统一质量总分；NA 与失败不计 0。"}
                  </div>
                  {content.data_quality?.warnings?.length ? (
                    <div className="mt-3 space-y-1">{content.data_quality.warnings.map((warning: string) => <p key={warning} className="rounded-md border border-warning/25 bg-warning-soft px-3 py-2 text-[11px] leading-5 text-warning">{warning}</p>)}</div>
                  ) : null}
                </div>
                <div>
                  <h3 className="section-title mb-2">执行统计</h3>
                  <dl className="grid grid-cols-2 gap-x-5">
                    <KeyValue label="成功" >{execution.successful_cases ?? 0}</KeyValue>
                    <KeyValue label="失败" >{execution.failed_cases ?? 0}</KeyValue>
                    <KeyValue label="等待 / 运行" >{`${execution.pending_cases ?? 0} / ${execution.running_cases ?? 0}`}</KeyValue>
                    <KeyValue label="完成度">{formatPercent(execution.completion_rate)}</KeyValue>
                    <KeyValue label="P50">{formatMs(execution.p50_ms)}</KeyValue>
                    <KeyValue label="P95">{formatMs(execution.p95_ms)}</KeyValue>
                    <KeyValue label="P99">{formatMs(execution.p99_ms)}</KeyValue>
                  </dl>
                  <div className="mt-4"><JsonViewer value={content.data_quality?.status_semantics} title="状态语义" /></div>
                </div>
              </div>
            ) : null}
            {tab === "metrics" ? (
              <div>
                <DataTable rows={metrics} columns={metricColumns} rowKey={(item) => item.metric_name} emptyTitle="暂无指标" />
                <div className="border-t border-line p-5">
                  <h3 className="mb-3 text-[13px] font-semibold">指标分布</h3>
                  {distributionRows.length ? (
                    <div className="h-[300px]">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={distributionRows} margin={{ top: 4, right: 10, left: -16, bottom: 20 }}>
                          <CartesianGrid stroke="#eaeef2" vertical={false} />
                          <XAxis dataKey="name" tick={{ fontSize: 10, fill: "#656d76" }} interval={0} angle={-20} textAnchor="end" height={50} />
                          <YAxis allowDecimals={false} tick={{ fontSize: 10, fill: "#656d76" }} />
                          <Tooltip />
                          <Legend wrapperStyle={{ fontSize: 11 }} />
                          {["0–0.2", "0.2–0.4", "0.4–0.6", "0.6–0.8", "0.8–1.0"].map((key, index) => <Bar key={key} dataKey={key} stackId="a" fill={BUCKET_COLORS[index]} maxBarSize={40} />)}
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  ) : <EmptyState compact title="暂无分布" />}
                </div>
              </div>
            ) : null}
            {tab === "low" ? (
              <div>
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
                  <span className="text-xs text-muted">指标</span>
                  <select className="input w-52" value={metricName} aria-label="低分指标" onChange={(event) => { setMetricName(event.target.value); setLowPage(1); }}>
                    {run.metric_names.map((name) => <option key={name} value={name}>{metricLabel(name)}</option>)}
                  </select>
                  <span className="text-xs text-muted">阈值</span>
                  <input type="number" className="input w-24" min={0} max={1} step={0.05} value={threshold} aria-label="低于此分数" onChange={(event) => { setThreshold(Math.max(0,Math.min(1,Number(event.target.value)))); setLowPage(1); }} />
                  <span className="text-xs text-muted">共 {low.data?.total ?? 0} 个低分用例</span>
                </div>
                {low.error ? <ErrorState message={low.error} onRetry={low.reload} /> : <DataTable rows={low.data?.items ?? []} columns={lowColumns} rowKey={(item) => item.case_id} loading={low.loading} footer={low.data && <Pagination page={lowPage} pages={low.data.pages} total={low.data.total} onChange={setLowPage}/>} emptyTitle="没有低分用例" emptyDescription="当前阈值下没有已完成的低分结果。" />}
              </div>
            ) : null}
            {tab === "retrieval" ? (
              <div className="p-5">
                {retrieval.error ? <ErrorState message={retrieval.error} onRetry={retrieval.reload} /> : (
                  <>
                    <div className="mb-4 flex flex-wrap gap-2">{((retrieval.data?.metric_names ?? []) as string[]).map((name) => <span key={name} className="rounded-full border border-line bg-[#f6f8fa] px-2 py-1 text-[11px] text-muted">{metricLabel(name)}</span>)}</div>
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{(retrieval.data?.metrics ?? []).map((item: Record<string, any>) => <div key={item.metric_name} className="rounded-md border border-line p-3"><p className="text-[11px] text-muted">{metricLabel(item.metric_name)}</p><p className="mt-1 font-mono text-lg">{formatScore(item.mean)}</p><p className="mt-1 text-[10px] text-muted">valid {item.scored_count} · 不适用 {item.not_applicable_count}</p></div>)}</div>
                    <div className="mt-5 overflow-hidden rounded-md border border-line">
                      <table className="data-table"><thead><tr><th>用例</th><th>问题</th><th>标准 Chunk</th><th>实际 Chunk</th><th>重叠</th><th>证据单元</th><th>文档</th></tr></thead>
                        <tbody>{retrievalCases.map((item) => <tr key={item.case_id}><td><button type="button" className="mono text-accent hover:underline" onClick={() => setCaseId(item.case_id)}>{shortId(item.case_id, 14)}</button></td><td><span className="block max-w-[260px] truncate">{item.question}</span></td><td><IdList ids={item.gold_chunk_ids} /></td><td><IdList ids={item.actual_chunk_ids} /></td><td><span className={item.id_alignment?.overlap_count ? "text-success" : "text-warning"}>{item.id_alignment?.overlap_count ?? 0} / {item.id_alignment?.gold_count ?? 0}</span></td><td><IdList ids={item.evidence_unit_ids} /></td><td><IdList ids={item.document_ids} /></td></tr>)}</tbody></table>
                      {!retrievalCases.length ? <p className="py-8 text-center text-xs text-muted">暂无检索用例</p> : null}
                    </div>
                    <p className="mt-3 text-[11px] leading-5 text-muted">Chunk ID、Document ID、Evidence Unit ID 属于不同标识体系；标签未对齐时不会把 0 分误判为检索能力差。</p>
                  </>
                )}
              </div>
            ) : null}
            {tab === "versions" ? (
              <div>
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
                  <span className="text-xs text-muted">历史版本</span>
                  <select className="input w-64" value={reportId || data.report_id} onChange={(event) => setReportId(event.target.value)}>
                    {versionPage.items.map((version) => <option key={version.report_id} value={version.report_id}>v{version.report_version} · {formatDate(version.generated_at)}</option>)}
                  </select>
                  <button type="button" className="btn btn-sm" onClick={() => setReportId("")}>最新</button>
                </div>
                <table className="data-table"><thead><tr><th>版本</th><th>状态</th><th>生成时间</th><th>内容哈希</th><th></th></tr></thead>
                  <tbody>{versionPage.items.map((version) => <tr key={version.report_id}><td className="mono">v{version.report_version}</td><td><StatusBadge status={version.report_status} /></td><td className="text-muted">{formatDate(version.generated_at)}</td><td className="mono text-[11px]">{shortId(version.content_hash, 20)}</td><td className="text-right"><button type="button" className="btn btn-sm" onClick={() => setReportId(version.report_id)}>查看</button></td></tr>)}</tbody></table>
                {!versionPage.items.length ? <EmptyState compact title="暂无历史版本" /> : null}
              </div>
            ) : null}
          </div>
        </>
      )}
      <CaseDetailDrawer runId={runId} caseId={caseId} onClose={() => setCaseId(null)} />
    </>
  );
}

function Stat({ label, value, tone = "" }: { label: string; value: string | number; tone?: string }) {
  return <div className="stat"><p className="stat-label">{label}</p><p className={`stat-value text-base ${tone}`}>{value}</p></div>;
}

function IdList({ ids }: { ids?: unknown[] }) {
  if (!Array.isArray(ids) || !ids.length) return <span className="text-xs text-muted">—</span>;
  return <span className="flex max-w-[200px] flex-wrap gap-1">{ids.slice(0, 3).map((id) => <span key={String(id)} className="mono rounded bg-[#eaeef2] px-1 py-0.5 text-[10px]" title={String(id)}>{shortId(String(id), 12)}</span>)}{ids.length > 3 ? <span className="text-[10px] text-muted">+{ids.length - 3}</span> : null}</span>;
}
