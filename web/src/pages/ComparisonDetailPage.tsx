import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Download, GitCompareArrows } from "lucide-react";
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

import { api, downloadFile, errorMessage } from "../lib/api";
import { formatScore, metricLabel, runName, shortId } from "../lib/format";
import type { Comparison, Run } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { ErrorState, KeyValue, LoadingState, PageHeader, Section, StatusBadge, Tabs } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

type ChangeTab = "all" | "improved" | "regressed" | "same" | "mixed" | "unmatched";

export function ComparisonDetailPage() {
  const { comparisonId = "" } = useParams();
  const { notify } = useToast();
  const [focusMetric, setFocusMetric] = useState("");
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState<ChangeTab>("all");
  const { data, loading, error, reload } = useApiData(
    async () => {
      const comparison = await api<Comparison>(`/v1/comparisons/${comparisonId}`);
      const [baseline, candidate] = await Promise.all([
        api<Run>(`/v1/runs/${comparison.baseline_run_id}`).catch(() => null),
        api<Run>(`/v1/runs/${comparison.candidate_run_id}`).catch(() => null),
      ]);
      return { ...comparison, baselineName: runName(baseline?.created_at), candidateName: runName(candidate?.created_at) };
    },
    [comparisonId],
  );

  const metrics = useMemo(() => (data?.report_content?.metrics ?? []) as Record<string, any>[], [data]);
  const cases = useMemo(() => (data?.cases ?? []) as Record<string, any>[], [data]);
  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return cases.filter(item => !needle || [item.case_id, item.question, item.baseline_answer, item.candidate_answer]
      .some(value => String(value ?? "").toLowerCase().includes(needle))).map(item => {
      if (!focusMetric) return item;
      const change = item.metric_changes?.find((row: { metric_name: string }) => row.metric_name === focusMetric);
      const delta = change?.delta;
      return { ...item, change: delta == null ? "unmatched" : delta > 0 ? "improved" : delta < 0 ? "regressed" : "same" };
    });
  }, [cases, focusMetric, query]);
  const filteredCases = tab === "all" ? results : results.filter(item => item.change === tab);
  const counts: Partial<Record<ChangeTab, number>> = { all: results.length };
  for (const item of results) {
    const key = item.change as ChangeTab;
    counts[key] = (counts[key] ?? 0) + 1;
  }
  const inspect = (metric: string, change: ChangeTab) => {
    setFocusMetric(metric);
    setTab(change);
    setQuery("");
    document.getElementById("paired-cases")?.scrollIntoView({block:"start"});
  };

  if (loading && !data) return <LoadingState label="加载对比报告" />;
  if (error || !data) return <ErrorState message={error || "对比不存在"} onRetry={reload} />;
  const content = data.report_content ?? {};
  const base = content.baseline ?? {};
  const candidate = content.candidate ?? {};
  const compatibility = data.compatibility ?? {};
  const conclusion = content.conclusion ?? {};
  const chartRows = metrics.map((item) => ({
    name: metricLabel(item.metric_name),
    "基线": item.baseline_avg_score,
    "候选": item.candidate_avg_score,
    Delta: item.delta,
    comparable: item.comparable,
  }));
  const metricColumns: Column<Record<string, any>>[] = [
    { key: "name", header: "指标", render: (item) => <span className="font-medium">{metricLabel(item.metric_name)}</span>, sortValue: (item) => item.metric_name },
    { key: "b", header: "基线", render: (item) => <span className="font-mono text-[11px]">{formatScore(item.baseline_avg_score)}</span>, sortValue: (item) => item.baseline_avg_score },
    { key: "c", header: "候选", render: (item) => <span className="font-mono text-[11px]">{formatScore(item.candidate_avg_score)}</span>, sortValue: (item) => item.candidate_avg_score },
    {
      key: "delta",
      header: "差值",
      render: (item) => item.delta === null ? <span className="text-xs text-muted">不可比</span> : <span className={`font-mono text-[11px] ${item.delta > 0 ? "text-success" : item.delta < 0 ? "text-danger" : "text-muted"}`}>{item.delta > 0 ? "+" : ""}{Number(item.delta).toFixed(3)}</span>,
      sortValue: (item) => item.delta,
    },
    { key: "improved", header: "变好", render: (item) => <button className="font-semibold text-success enabled:hover:underline disabled:text-muted" disabled={!item.improved_count} onClick={() => inspect(item.metric_name, "improved")}>{item.improved_count ?? 0}</button> },
    { key: "regressed", header: "变差", render: (item) => <button className="font-semibold text-danger enabled:hover:underline disabled:text-muted" disabled={!item.regressed_count} onClick={() => inspect(item.metric_name, "regressed")}>{item.regressed_count ?? 0}</button> },
    { key: "paired", header: "配对数", render: (item) => <span className="tabular-nums">{item.paired_cases ?? 0}</span> },
    { key: "version", header: "规则", render: (item) => <span className={`mono text-[10px] ${item.metric_version_match ? "text-muted" : "text-warning"}`}>{item.metric_version_match ? item.baseline_metric_version ?? "—" : "版本不一致"}</span> },
  ];

  const exportFile = async (format: "json" | "html") => {
    try {
      await downloadFile(`/v1/comparisons/${data.comparison_id}/export?format=${format}`, `comparison-${data.comparison_id}.${format}`);
      notify("success", `已导出 ${format.toUpperCase()}`);
    } catch (err) {
      notify("error", errorMessage(err));
    }
  };

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/comparisons" className="inline-flex items-center gap-1 hover:text-accent"><ArrowLeft size={12} /> 版本对比</Link>}
        title={<span className="flex items-center gap-2"><GitCompareArrows size={18} className="text-muted" />{data.comparison_name}</span>}
        description={`基线 ${data.baselineName} → 候选 ${data.candidateName}`}
        actions={<><button type="button" className="btn" onClick={() => void exportFile("json")}><Download size={14} /> JSON</button><button type="button" className="btn" onClick={() => void exportFile("html")}><Download size={14} /> HTML</button></>}
      />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Mini label="共同用例" value={compatibility.common_case_count ?? 0} />
        <Mini label="变好" value={conclusion.improved_cases ?? 0} tone="text-success" />
        <Mini label="变差" value={conclusion.regressed_cases ?? 0} tone="text-danger" />
        <Mini label="持平" value={conclusion.same_cases ?? 0} />
        <Mini label="未匹配" value={conclusion.unmatched_cases ?? 0} tone="text-warning" />
        <Mini label="可比指标" value={metrics.filter((item) => item.comparable).length} />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_1fr]">
        <Section title="基线" description={base.dataset?.dataset_name ?? "数据集"}>
          <div className="grid grid-cols-2 gap-x-5 p-4"><KeyValue label="评测任务">{data.baselineName}</KeyValue><KeyValue label="状态"><StatusBadge status={base.run_status} /></KeyValue><KeyValue label="评测目标">{base.target?.target_name ?? "—"}</KeyValue><KeyValue label="评审模型">{base.judge_model?.name ?? "—"}</KeyValue><KeyValue label="版本" >{base.dataset?.version_no ? `v${base.dataset.version_no}` : "—"}</KeyValue><KeyValue label="已评分">{base.overall?.scored_results ?? "—"}</KeyValue></div>
        </Section>
        <Section title="候选" description={candidate.dataset?.dataset_name ?? "数据集"}>
          <div className="grid grid-cols-2 gap-x-5 p-4"><KeyValue label="评测任务">{data.candidateName}</KeyValue><KeyValue label="状态"><StatusBadge status={candidate.run_status} /></KeyValue><KeyValue label="评测目标">{candidate.target?.target_name ?? "—"}</KeyValue><KeyValue label="评审模型">{candidate.judge_model?.name ?? "—"}</KeyValue><KeyValue label="版本" >{candidate.dataset?.version_no ? `v${candidate.dataset.version_no}` : "—"}</KeyValue><KeyValue label="已评分">{candidate.overall?.scored_results ?? "—"}</KeyValue></div>
        </Section>
      </div>

      {(compatibility.warnings ?? []).length ? (
        <div className="mt-4 space-y-1">{(compatibility.warnings as string[]).map((warning) => <p key={warning} className="rounded-md border border-warning/25 bg-warning-soft px-3 py-2 text-xs text-warning">{warning}</p>)}</div>
      ) : null}

      <Section className="mt-4" title="指标对比" description="差值仅使用已完成且配对的用例；不可比指标不计算差值。">
        <DataTable rows={metrics} columns={metricColumns} rowKey={(item) => item.metric_name} emptyTitle="暂无指标" />
        <div className="h-[310px] border-t border-line p-4">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartRows} margin={{ top: 10, right: 16, left: -16, bottom: 30 }}>
              <CartesianGrid stroke="#eaeef2" vertical={false} />
              <XAxis dataKey="name" tick={{ fontSize: 10, fill: "#656d76" }} interval={0} angle={-20} textAnchor="end" height={55} />
              <YAxis domain={[0, 1]} tick={{ fontSize: 10, fill: "#656d76" }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="基线" fill="#8c959f" maxBarSize={24} />
              <Bar dataKey="候选" fill="#315fee" maxBarSize={24} />
            </BarChart>
          </ResponsiveContainer>
          <div className="mt-1 text-[10px] text-muted">分组柱状图使用各指标全体已完成均值；逐题差值见下方。</div>
        </div>
      </Section>

      <div id="paired-cases" className="scroll-mt-20" />
      <Section className="mt-4" title="逐题对比" description="左右双栏展示真实答案、检索证据与指标变化。">
        <div className="flex flex-wrap items-center gap-3 px-4 pt-3">
          <input aria-label="搜索对比用例" className="input min-w-[160px] flex-1" placeholder="搜索问题、答案或用例 ID" value={query} onChange={e=>setQuery(e.target.value)}/>
          <select className="input w-auto max-w-full" aria-label="按指标查看变化" value={focusMetric}
            onChange={e => { setFocusMetric(e.target.value); setTab("all"); }}>
            <option value="">综合变化</option>
            {metrics.map(metric => <option key={metric.metric_name} value={metric.metric_name}>{metricLabel(metric.metric_name)}</option>)}
          </select>
        </div>
        <Tabs value={tab} onChange={setTab} tabs={[
          { value: "all", label: "全部" }, { value: "improved", label: "变好" },
          { value: "regressed", label: "变差" }, { value: "same", label: "持平" },
          { value: "mixed", label: "混合" }, { value: "unmatched", label: "不可比" },
        ]} counts={counts} />
        {filteredCases.length ? (
          <div className="divide-y divide-line">
            {filteredCases.map((item) => (
              <div key={item.case_id} className="p-4">
                <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
                  <span className="mono text-muted">{shortId(item.case_id, 18)}</span>
                  <StatusBadge status={item.change} label={changeLabel(item.change)} tone={item.change === "improved" ? "success" : item.change === "regressed" ? "danger" : item.change === "unmatched" ? "warning" : "neutral"} />
                  <span className="min-w-0 flex-1 break-words text-sm font-medium">{item.question || "—"}</span>
                </div>
                <div className="grid gap-4 lg:grid-cols-2">
                  <Side title="基线" value={item.baseline_answer} status={item.baseline_execution_status} metrics={item.baseline_metric_scores} changes={item.metric_changes} side="baseline" evidence={item.baseline_evidence} />
                  <Side title="候选" value={item.candidate_answer} status={item.candidate_execution_status} metrics={item.candidate_metric_scores} changes={item.metric_changes} side="candidate" evidence={item.candidate_evidence} />
                </div>
              </div>
            ))}
          </div>
        ) : <p className="px-4 py-10 text-center text-xs text-muted">该分类下暂无用例。</p>}
      </Section>
    </>
  );
}

function Side({ title, value, status, metrics, changes, side, evidence }: {
  title: string;
  value: unknown;
  status?: string;
  metrics: Record<string, number> | undefined;
  changes: Record<string, any>[];
  side: "baseline" | "candidate";
  evidence: unknown[];
}) {
  return (
    <div className="rounded-md border border-line bg-[#f6fafd]/40 p-3">
      <div className="mb-2 flex items-center justify-between"><span className="text-[11px] font-semibold uppercase tracking-wide text-muted">{title}</span><StatusBadge status={status} /></div>
      <p className="whitespace-pre-wrap break-words text-[13px] leading-6">{String(value || "—")}</p>
      <div className="mt-3 space-y-1">
        {changes.map((change) => {
          const score = metrics?.[change.metric_name];
          const delta = change.delta;
          return <div key={change.metric_name} className={`flex items-center justify-between rounded px-2 py-1 text-[11px] ${delta > 0 ? "bg-success-soft/60" : delta < 0 ? "bg-danger-soft/60" : ""}`}><span>{metricLabel(change.metric_name)}</span><span className="flex items-center gap-2"><span className="font-mono">{score === undefined ? "—" : formatScore(score)}</span>{side === "candidate" && delta !== null && delta !== undefined ? <span className={delta > 0 ? "text-success" : delta < 0 ? "text-danger" : "text-muted"}>{delta > 0 ? "+" : ""}{Number(delta).toFixed(3)}</span> : null}</span></div>;
        })}
      </div>
      <div className="mt-2 text-[10px] text-muted">证据片段：{Array.isArray(evidence) ? evidence.length : 0}{side === "baseline" ? " · 基线" : " · 候选"}</div>
    </div>
  );
}

function Mini({ label, value, tone = "" }: { label: string; value: number; tone?: string }) {
  return <div className="stat"><p className="stat-label">{label}</p><p className={`stat-value text-base ${tone}`}>{value}</p></div>;
}

function changeLabel(change: string) {
  return { improved: "变好", regressed: "变差", same: "持平", mixed: "混合", unmatched: "不可比" }[change] ?? change;
}
