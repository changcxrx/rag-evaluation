import { useState } from "react";
import { Link } from "react-router-dom";
import { FileBarChart2 } from "lucide-react";

import { api } from "../lib/api";
import { formatDate, runName } from "../lib/format";
import type { Page, Run } from "../lib/types";
import { resourceNames } from "../lib/resourceNames";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { ErrorState, PageHeader, Pagination, Section, StatusBadge } from "../ui/Primitives";

export function ReportsPage() {
  const [page, setPage] = useState(1);
  const { data, loading, error, reload } = useApiData(
    async () => { const runs = await api<Page<Run>>(`/v1/runs?page=${page}&page_size=20`); return { runs, ...await resourceNames(runs.items) }; },
    [page],
  );
  const columns: Column<Run>[] = [
    { key: "run", header: "评测任务", render: (run) => <Link to={`/runs/${run.run_id}/report`} className="mono font-medium text-accent hover:underline">{runName(run.created_at)}</Link>, sortValue: (run) => run.created_at },
    { key: "dataset", header: "数据集", render: (run) => <Link to={`/datasets/${run.dataset_id}`} className="block max-w-[220px] truncate text-accent hover:underline" title={data?.datasetNames.get(run.dataset_id) ?? "名称不可用"}>{data?.datasetNames.get(run.dataset_id) ?? "名称不可用"}</Link> },
    { key: "target", header: "评测目标", render: (run) => <Link to={`/targets/${run.target_id}`} className="block max-w-[220px] truncate text-accent hover:underline" title={data?.targetNames.get(run.target_id) ?? "名称不可用"}>{data?.targetNames.get(run.target_id) ?? "名称不可用"}</Link> },
    { key: "cases", header: "用例数", render: (run) => <span className="tabular-nums">{run.total_cases}</span> },
    { key: "status", header: "执行状态", render: (run) => <StatusBadge status={run.status} /> },
    { key: "created", header: "创建时间", render: (run) => <span className="text-muted">{formatDate(run.created_at)}</span>, sortValue: (run) => run.created_at },
    { key: "action", header: "", render: (run) => <Link className="btn btn-sm" to={`/runs/${run.run_id}/report`}><FileBarChart2 size={12} /> 打开报告</Link> },
  ];
  return (
    <>
      <PageHeader title="评测报告" eyebrow="评测 / 报告" description="按评测任务打开版本化报告。尚未生成报告的任务可在报告页生成首份报告。" />
      <Section>
        <div className="flex items-center justify-between border-b border-line px-4 py-3"><span className="text-xs text-muted">真实评测任务列表 · 报告读取持久化结果</span><span className="text-xs text-muted">共 {data?.runs.total ?? 0} 条</span></div>
        {error ? <ErrorState message={error} onRetry={reload} /> : <DataTable rows={data?.runs.items ?? []} columns={columns} rowKey={(run) => run.run_id} loading={loading} emptyTitle="暂无评测任务" emptyDescription="完成一次评测后即可查看报告。" footer={data ? <Pagination page={data.runs.page} pages={data.runs.pages} total={data.runs.total} onChange={setPage} /> : null} />}
      </Section>
    </>
  );
}
