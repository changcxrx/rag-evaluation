import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowRight, CheckCircle2, ClipboardList, Database, FileBarChart2,
  Plus, RefreshCw, Server, type LucideIcon,
} from "lucide-react";
import {
  Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";

import { api } from "../lib/api";
import { formatPercent, formatScore, metricLabel, runName, shortDate, statusLabel } from "../lib/format";
import type { Dataset, MetricSummary, Page, Run, Target } from "../lib/types";
import { resourceNames } from "../lib/resourceNames";
import { useApiData } from "../lib/useApi";
import { EmptyState, ErrorState, LoadingState, StatusBadge } from "../ui/Primitives";

const colors: Record<string, string> = {
  completed: "#3967ed", partial: "#f3b347", failed: "#ed6b76", canceled: "#c8d2e4",
  running: "#12b69b", queued: "#8f77ed", pending: "#83adff", cancel_requested: "#956335",
};

function Total({ label, value, extra, icon: Icon, to, tone }: {
  label: string; value: string | number; extra: string; icon: LucideIcon; to: string; tone: string;
}) {
  return (
    <Link to={to} className="card relative min-w-0 p-4 transition-colors hover:border-accent/50 sm:p-5">
      <span className={`absolute right-4 top-4 flex h-8 w-8 items-center justify-center rounded-[10px] sm:right-5 sm:top-5 sm:h-10 sm:w-10 ${tone}`}><Icon size={20} strokeWidth={1.8} /></span>
      <span className="block text-[13px] font-medium text-muted">{label}</span>
      <strong className="mt-2 block text-[26px] font-semibold leading-9 tracking-tight sm:text-[30px]">{value}</strong>
      <span className="mt-2 block text-xs text-muted">{extra}</span>
    </Link>
  );
}

function Trend({ runs }: { runs: Run[] }) {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"rate" | "failed">("rate");
  const points = runs.filter(run => run.successful_cases + run.failed_cases > 0).slice().reverse().map(run => ({
    id: run.run_id, time: shortDate(run.created_at), success: run.successful_cases, failed: run.failed_cases,
    rate: Math.round(run.successful_cases * 1000 / (run.successful_cases + run.failed_cases)) / 10,
  }));
  const color = mode === "rate" ? colors.completed : colors.failed;
  return (
    <section className="card min-w-0 px-4 pb-4 pt-5 sm:px-5">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
        <h2 className="section-title">用例执行趋势</h2>
        <div className="flex rounded-lg bg-canvas p-1">
          {(["rate", "failed"] as const).map(key =>
            <button type="button" key={key} aria-pressed={mode === key} onClick={() => setMode(key)}
              className={`rounded-md px-3 py-1 text-xs ${mode === key ? "bg-white font-semibold text-accent shadow-sm" : "text-muted hover:text-ink"}`}>
              {key === "rate" ? "成功率" : "失败数"}
            </button>)}
        </div>
      </div>
      {points.length ? <div className="h-[214px]">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={points} margin={{ left: -7, right: 14, top: 9, bottom: 0 }} className="cursor-pointer"
            onClick={(state) => { const id = state?.activePayload?.[0]?.payload?.id; if (id) navigate("/runs/" + id); }}>
            <defs><linearGradient id="trend" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.21}/>
              <stop offset="100%" stopColor={color} stopOpacity={0.015}/>
            </linearGradient></defs>
            <CartesianGrid vertical={false} strokeDasharray="4 4" stroke="#e3e9f3" />
            <XAxis dataKey="time" tickFormatter={v => String(v).replace(" ", " · ")} minTickGap={28} tickMargin={11} height={35} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "#75829b" }} />
            <YAxis width={53} allowDecimals={false} domain={mode === "rate" ? [0,100] : [0, "auto"]} ticks={mode === "rate" ? [0,25,50,75,100] : undefined} unit={mode === "rate" ? "%" : ""} tickLine={false} axisLine={false} tick={{ fontSize: 11, fill: "#75829b" }} />
            <Tooltip cursor={{stroke:"#98aeda",strokeDasharray:"4 3"}} content={({ active, payload }) => {
              const point = payload?.[0]?.payload as typeof points[number] | undefined;
              return active && point ? <div className="rounded-lg border border-line bg-white p-3 text-xs shadow-lg">
                <p className="mb-1 font-semibold">{point.time}</p>
                <p>成功 {point.success} · 失败 {point.failed}</p>
                <p className="mt-1 text-accent">成功率 {point.rate}%</p>
              </div> : null;
            }} />
            <Area dataKey={mode} type="monotone" stroke={color} strokeWidth={2.5} fill="url(#trend)" isAnimationActive={false}
              dot={points.length < 31 ? { r:3.25, strokeWidth:2, fill:"#fff" } : false} activeDot={{r:5, strokeWidth:2}}/>
          </AreaChart>
        </ResponsiveContainer>
      </div> : <EmptyState title="暂无执行记录" compact />}
    </section>
  );
}

function Distribution({ runs }: { runs: Run[] }) {
  const dataset = Object.keys(colors).map(status => ({
    status, count: runs.filter(run => run.status === status).length,
  })).filter(item => item.count);
  return <section className="card min-w-0 p-5">
    <h2 className="section-title">任务状态分布</h2>
    {!runs.length ? <EmptyState title="暂无任务" compact /> :
      <div className="mt-4 flex min-h-[220px] flex-wrap items-center justify-center gap-3">
        <div className="relative h-[170px] w-[170px] shrink-0">
          <PieChart width={170} height={170}>
            <Pie data={dataset} dataKey="count" innerRadius={59} outerRadius={79} startAngle={90} endAngle={-270}
              paddingAngle={dataset.length > 1 ? 2 : 0} cornerRadius={3} stroke="none" isAnimationActive={false}>
              {dataset.map(item => <Cell key={item.status} fill={colors[item.status]} />)}
            </Pie>
          </PieChart>
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
            <strong className="text-[28px] font-semibold leading-9">{runs.length}</strong>
            <span className="text-xs text-muted">任务数</span>
          </div>
        </div>
        <div className="min-w-[144px] flex-1 space-y-1">
          {dataset.map(({status,count}) => (
            <Link key={status} to={`/runs?status=${status}`} className="grid grid-cols-[1fr_auto_46px] items-center gap-2 rounded-md px-1 py-2 text-[13px] hover:bg-canvas">
              <span className="flex items-center gap-2 whitespace-nowrap"><span className="h-2.5 w-2.5 rounded-[3px]" style={{background:colors[status]}} />{statusLabel(status)}</span>
              <strong className="font-semibold">{count}</strong>
              <span className="text-right text-xs text-muted">{formatPercent(count / runs.length)}</span>
            </Link>
          ))}
        </div>
      </div>}
  </section>;
}

function Scores({ runs }: { runs: Run[] }) {
  const [selection, setSelection] = useState("");
  const eligible = runs.filter(run => ["completed","partial"].includes(run.status) && run.metric_names.length);
  const { data, loading, error, reload } = useApiData(async () => {
    const options = selection ? eligible.filter(run => run.run_id === selection) : eligible.slice(0,8);
    for (const run of options) {
      const summary = await api<MetricSummary>(`/v1/runs/${run.run_id}/metrics/summary`);
      if (selection || summary.items.some(item => item.scored > 0)) return { run, summary };
    }
    return null;
  }, [runs, selection]);
  return <section className="card min-w-0">
    <div className="panel-header">
      <h2 className="section-title">评测指标</h2>
      <select aria-label="查看任务指标" className="input w-auto max-w-full" value={selection} onChange={e=>setSelection(e.target.value)}>
        <option value="">最近有分数的任务（近 8 次）</option>
        {eligible.map(run=><option key={run.run_id} value={run.run_id}>{runName(run.created_at)}</option>)}
      </select>
    </div>
    {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <LoadingState /> : !data ? <EmptyState title="暂无有效分数" compact /> :
      <div className="p-5">
        <div className="mb-4 flex flex-wrap items-center gap-3 text-xs text-muted">
          <Link className="font-medium text-accent" to={`/runs/${data.run.run_id}?tab=metrics`}>{runName(data.run.created_at)}</Link>
          <span>有效分数 {data.summary.scored_results} 项</span>
          <Link className="ml-auto inline-flex items-center gap-1 text-accent" to={`/runs/${data.run.run_id}/report`}>查看报告 <ArrowRight size={13}/></Link>
        </div>
        <div className="grid gap-x-8 gap-y-3 lg:grid-cols-2">
          {data.summary.items.map(item =>
            <Link key={item.metric_name} title={`查看用例 · 有效分数 ${item.scored} / ${item.total}`}
              to={`/runs/${data.run.run_id}?tab=cases&metric=${encodeURIComponent(item.metric_name)}`}
              className="grid grid-cols-[minmax(90px,1fr)_1fr_48px] items-center gap-3 text-[13px] hover:text-accent">
              <span className="truncate">{metricLabel(item.metric_name)}</span>
              <div className="h-2 rounded-full bg-slate-100"><div className="h-full rounded-full bg-accent" style={{width:formatPercent(item.avg_score ?? 0)}}/></div>
              <span className="text-right tabular-nums">{formatScore(item.avg_score)}</span>
            </Link>)}
        </div>
      </div>}
  </section>;
}

export function DashboardPage() {
  const [limit, setLimit] = useState(20);
  const [failedOnly, setFailedOnly] = useState(false);
  const { data, loading, error, reload } = useApiData(async () => {
    const [datasets, targets, runs] = await Promise.all([
      api<Page<Dataset>>("/v1/datasets?page=1&page_size=100"),
      api<Page<Target>>("/v1/targets?page=1&page_size=100"),
      api<Page<Run>>(`/v1/runs?page=1&page_size=${limit}`),
    ]);
    const datasetNames = new Map(datasets.items.map(row => [row.dataset_id,row.name]));
    const targetNames = new Map(targets.items.map(row => [row.target_id,row.name]));
    const missing = runs.items.filter(run => !datasetNames.has(run.dataset_id) || !targetNames.has(run.target_id));
    if (missing.length) {
      const names = await resourceNames(missing);
      names.datasetNames.forEach((value,key) => datasetNames.set(key,value));
      names.targetNames.forEach((value,key) => targetNames.set(key,value));
    }
    return { datasets, targets, runs, datasetNames, targetNames };
  }, [limit]);
  const running = data?.runs.items.filter(run => ["pending","running","queued","cancel_requested"].includes(run.status)).length ?? 0;
  useEffect(() => {
    if (!running || loading || error) return;
    const timer = window.setTimeout(reload,10000);
    return () => window.clearTimeout(timer);
  }, [running,loading,error,reload]);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <LoadingState label="加载工作台"/>;
  const { runs, datasets, targets, datasetNames, targetNames } = data;
  const success = runs.items.reduce((sum,run) => sum + run.successful_cases,0);
  const failed = runs.items.reduce((sum,run) => sum + run.failed_cases,0);
  const rows = runs.items.filter(run => !failedOnly || run.failed_cases > 0).slice(0, 5);
  const scope = runs.total > runs.items.length ? `近 ${runs.items.length} 次` : "全部任务";
  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="page-title">评测概览</h1>
      <div className="flex items-center gap-2">
        <select aria-label="任务统计范围" className="input w-auto" value={limit} onChange={event => setLimit(Number(event.target.value))}>
          {[10,20,50,100].map(count => <option key={count} value={count}>最近 {count} 次评测</option>)}
        </select>
        <button className="btn px-2.5" type="button" onClick={reload} disabled={loading} aria-label="刷新工作台" title="刷新工作台"><RefreshCw size={15} className={loading ? "animate-spin" : ""}/></button>
        <Link to="/runs/new" className="btn btn-primary"><Plus size={16}/>新建评测</Link>
      </div>
    </div>
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-5">
      <Total label="评测任务" value={runs.total} extra={`${scope} · 进行中 ${running}`} icon={ClipboardList} to="/runs" tone="bg-blue-50 text-accent"/>
      <Total label="用例成功率" value={success+failed ? formatPercent(success/(success+failed)) : "—"} extra={`成功 ${success} / 执行 ${success+failed}`} icon={CheckCircle2} to="/runs" tone="bg-emerald-50 text-emerald-600"/>
      <Total label="数据集" value={datasets.total} extra={`${datasets.pages > 1 ? "前 100 组" : "共"} ${datasets.items.reduce((sum,d)=>sum+d.sample_count,0)} 条样本`} icon={Database} to="/datasets" tone="bg-violet-50 text-violet-600"/>
      <Total label="评测目标" value={targets.total} extra={`${targets.pages > 1 ? "前 100 个 · " : ""}已启用 ${targets.items.filter(t=>t.enabled).length} 个`} icon={Server} to="/targets" tone="bg-orange-50 text-orange-600"/>
    </div>
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(385px,1fr)]">
      <Trend runs={runs.items}/>
      <Distribution runs={runs.items}/>
    </div>
    <section className="card">
      <div className="panel-header">
        <h2 className="section-title">最近评测任务</h2>
        <div className="flex items-center gap-5 text-xs">
          <label className="flex cursor-pointer items-center gap-2 text-muted"><input type="checkbox" checked={failedOnly} onChange={e=>setFailedOnly(e.target.checked)} className="accent-accent"/>含失败用例</label>
          <Link className="inline-flex items-center gap-1 font-medium text-accent" to="/runs">全部任务 <ArrowRight size={14}/></Link>
        </div>
      </div>
      {!rows.length ? <EmptyState title={failedOnly ? "当前范围内没有失败用例" : "暂无评测任务"} compact/> :
        <div className="overflow-x-auto">
          <table className="data-table min-w-[760px]">
            <thead><tr>{["评测任务","数据集","评测目标","成功 / 总用例","执行状态","创建时间","操作"].map(label=><th key={label}>{label}</th>)}</tr></thead>
            <tbody>{rows.map(run => <tr key={run.run_id}>
              <td><Link to={`/runs/${run.run_id}`} className="font-medium text-accent hover:underline">{runName(run.created_at)}</Link></td>
              <td><Link to={`/datasets/${run.dataset_id}`} className="block max-w-[210px] truncate hover:text-accent">{datasetNames.get(run.dataset_id)}</Link></td>
              <td><Link to={`/targets/${run.target_id}`} className="block max-w-[175px] truncate hover:text-accent">{targetNames.get(run.target_id)}</Link></td>
              <td><Link className="hover:text-accent" to={`/runs/${run.run_id}?tab=cases${failedOnly ? "&filter=failed" : ""}`}>{run.successful_cases} <span className="text-muted">/ {run.total_cases}</span></Link></td>
              <td><StatusBadge status={run.status}/></td>
              <td className="whitespace-nowrap"><span className="text-muted">{shortDate(run.created_at)}</span></td>
              <td><Link to={`/runs/${run.run_id}/report`} className="inline-flex items-center gap-1 text-accent hover:underline"><FileBarChart2 size={14}/>报告</Link></td>
            </tr>)}</tbody>
          </table>
        </div>}
    </section>
    <Scores key={limit} runs={runs.items}/>
  </div>;
}
