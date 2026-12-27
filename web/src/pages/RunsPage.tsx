import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { GitCompareArrows, Play, Search } from "lucide-react";

import { api } from "../lib/api";
import { formatDate, runName, statusLabel } from "../lib/format";
import type { CaseSummary, Page, Run, ScoringStatus } from "../lib/types";
import { resourceNames } from "../lib/resourceNames";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { ErrorState, PageHeader, Pagination, Section, StatusBadge } from "../ui/Primitives";

const RUNS_PAGE_SIZE = 10;

export function RunsPage() {
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [picked, setPicked] = useState<Run[]>([]);
  const [search, setSearch] = useState("");

  const { data, loading, error, reload } = useApiData(async () => {
    const runs = await api<Page<Run>>(`/v1/runs?page=${page}&page_size=${RUNS_PAGE_SIZE}${status ? `&status=${encodeURIComponent(status)}` : ""}`);
    const scores = Promise.all(runs.items.map(async (run) => {
      try {
        return [run.run_id, await api<ScoringStatus>(`/v1/runs/${run.run_id}/scoring`)] as const;
      } catch {
        return [run.run_id, null] as const;
      }
    }));
    const failures = Promise.all(runs.items.filter((run) => ["failed", "partial"].includes(run.status)).map(async (run) => {
      try {
        const cases = await api<Page<CaseSummary>>(`/v1/runs/${run.run_id}/cases?status=failed&page=1&page_size=3`);
        const details = cases.items.filter((item) => item.error_message).map((item) => `用例 ${item.case_id}：${item.error_message}`);
        return [run.run_id, details.length ? details.join("\n") + (cases.total > cases.items.length ? "\n更多失败原因请查看任务详情。" : "") : "未记录具体错误，请查看任务详情。"] as const;
      } catch {
        return [run.run_id, "无法加载具体失败原因，请查看任务详情。"] as const;
      }
    }));
    const [scoring, failureDetails, names] = await Promise.all([scores, failures, resourceNames(runs.items)]);
    return {
      runs,
      failureDetails: new Map(failureDetails),
      ...names,
      scoring: new Map(scoring),
    };
  }, [page, status]);

  const rows = useMemo(() => {
    const items = data?.runs.items ?? [];
    const needle = search.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((run) =>
      [runName(run.created_at), run.run_id, data?.datasetNames.get(run.dataset_id) ?? "", data?.targetNames.get(run.target_id) ?? ""].some((value) => value.toLowerCase().includes(needle)),
    );
  }, [data, search]);

  const columns: Column<Run>[] = [
    {
      key: "select", header: "对比",
      render: run => {
        const index = picked.findIndex(item => item.run_id === run.run_id);
        const different = picked.length > 0 && (run.dataset_id !== picked[0].dataset_id || run.version_id !== picked[0].version_id);
        const disabled = index < 0 && (picked.length === 2 || different);
        return <input type="checkbox" checked={index >= 0} disabled={disabled}
          className="h-4 w-4 align-middle accent-accent disabled:opacity-40"
          aria-label={`选择任务 ${runName(run.created_at)} 对比`}
          title={different ? "需选择同一数据集版本" : "勾选两个任务进行对比"}
          onChange={() => setPicked(index >= 0 ? picked.filter(item => item.run_id !== run.run_id) : [...picked, run])}/>;
      },
    },
    {
      key: "run",
      header: "评测任务",
      render: (run) => (
        <Link to={`/runs/${run.run_id}`} className="block whitespace-nowrap">
          <span className="mono font-medium text-accent hover:underline">{runName(run.created_at)}</span>
          <span className="block text-xs text-muted">{formatDate(run.created_at)}</span>
        </Link>
      ),
      sortValue: (run) => run.created_at,
    },
    {
      key: "resources", header: "数据集 / 评测目标",
      render: run => (
        <div className="w-40 space-y-0.5 2xl:w-60">
          <Link to={`/datasets/${run.dataset_id}`} className="block truncate text-ink hover:text-accent hover:underline" title={data?.datasetNames.get(run.dataset_id) ?? "名称不可用"}>{data?.datasetNames.get(run.dataset_id) ?? "名称不可用"}</Link>
          <Link to={`/targets/${run.target_id}`} className="block truncate text-xs text-muted hover:text-accent hover:underline" title={data?.targetNames.get(run.target_id) ?? "名称不可用"}>{data?.targetNames.get(run.target_id) ?? "名称不可用"}</Link>
        </div>
      ),
    },
    { key: "cases", header: "成功 / 总数", render: (run) => <span className="whitespace-nowrap tabular-nums">{run.successful_cases} / {run.total_cases}</span>, sortValue: (run) => run.total_cases },
    { key: "execution", header: "执行状态", render: (run) => {
      const descriptions: Record<string, string> = {
        completed: "已完成：所有用例执行成功。",
        failed: `执行失败：${run.failed_cases} 个用例失败。`,
        partial: `部分完成：${run.successful_cases} 个用例成功，${run.failed_cases} 个用例失败。`,
        canceled: "已取消：任务已停止，已完成的用例结果保留。",
        pending: "等待中：任务等待执行。", queued: "排队中：任务等待执行。", running: "运行中：正在执行用例。",
      };
      const message = [descriptions[run.status] ?? `当前状态：${statusLabel(run.status)}`, data?.failureDetails.get(run.run_id)].filter(Boolean).join("\n");
      return <span title={message} aria-label={message} tabIndex={0} className="inline-flex"><StatusBadge status={run.status} /></span>;
    }, sortValue: (run) => run.status },
    {
      key: "scoring",
      header: "评分状态",
      render: (run) => {
        const scoring = data?.scoring.get(run.run_id);
        if (!scoring) return <span className="text-xs text-muted">—</span>;
        if (!scoring.expected_results || (["failed", "canceled"].includes(run.status) && !scoring.result_count)) return <span className="whitespace-nowrap text-xs text-muted">未评分</span>;
        return <StatusBadge status={scoring.scoring_status} label={`${statusLabel(scoring.scoring_status)} · ${scoring.result_count}/${scoring.expected_results}`} />;
      },
    },
    { key: "go", header: "操作", render: run => <Link className="btn btn-sm whitespace-nowrap" to={`/runs/${run.run_id}/report`}>查看报告</Link> },
  ];

  return (
    <>
      <PageHeader title="评测任务" eyebrow="评测 / 任务"
        description="查看执行和评分进度。勾选同一数据集版本的两个任务即可对比。"
        actions={<Link to="/runs/new" className="btn btn-primary"><Play size={14} /> 新建评测</Link>} />
      {picked.length > 0 && <div className="mb-3 flex flex-wrap items-center gap-3 rounded-xl border border-accent/20 bg-accent-soft px-4 py-3 text-[13px]">
        <span>基线 {runName(picked[0].created_at)}</span>
        <span className="text-muted">{picked[1] ? `候选 ${runName(picked[1].created_at)}` : "请再选一个同数据集版本的任务"}</span>
        <button className="btn btn-sm ml-auto" onClick={()=>setPicked([])}>清空</button>
        {picked[1] && <Link className="btn btn-sm btn-primary" to={`/comparisons?baseline=${picked[0].run_id}&candidate=${picked[1].run_id}`}><GitCompareArrows size={14}/>对比任务</Link>}
      </div>}
      <Section>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <div className="relative w-full sm:w-64">
              <Search size={14} className="pointer-events-none absolute left-3 top-2.5 text-muted" />
              <input className="input pl-9" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="筛选当前页任务、数据集或目标" />
            </div>
            <select className="input w-40" value={status} onChange={(event) => { setStatus(event.target.value); setPage(1); setParams(event.target.value ? { status: event.target.value } : {}); }}>
              <option value="">全部状态</option>
              <option value="pending">等待中</option>
              <option value="queued">排队中</option>
              <option value="running">运行中</option>
              <option value="completed">已完成</option>
              <option value="partial">部分完成</option>
              <option value="failed">失败</option>
              <option value="cancel_requested">取消中</option>
              <option value="canceled">已取消</option>
            </select>
          </div>
          <span className="text-xs text-muted">每页 {RUNS_PAGE_SIZE} 条 · 共 {data?.runs.total ?? 0} 条</span>
        </div>
        {error ? <ErrorState message={error} onRetry={reload} /> : (
          <DataTable rows={rows} columns={columns} rowKey={(run) => run.run_id} loading={loading}
            emptyTitle={search || status ? "没有符合条件的任务" : "暂无评测任务"} emptyDescription={search || status ? "请调整搜索词或执行状态。" : "选择数据集与评测目标，创建首次评测。"}
            emptyAction={<Link className="btn btn-primary btn-sm" to="/runs/new">创建评测</Link>} />
        )}
        {!loading && !error && data && (
          <Pagination page={data.runs.page} pages={data.runs.pages} total={data.runs.total} onChange={setPage} />
        )}
      </Section>
    </>
  );
}
