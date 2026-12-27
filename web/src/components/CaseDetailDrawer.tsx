import type { ReactNode } from "react";
import { api } from "../lib/api";
import { formatMs, metricLabel, shortId } from "../lib/format";
import type { CaseDetail, CaseMetricResponse, MetricResult } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { DetailDrawer } from "../ui/DetailDrawer";
import { JsonViewer } from "../ui/JsonViewer";
import { ErrorState, LoadingState, MetricValue, StatusBadge } from "../ui/Primitives";

export function CaseDetailDrawer({
  runId,
  caseId,
  onClose,
}: {
  runId: string;
  caseId: string | null;
  onClose: () => void;
}) {
  const detail = useApiData(
    () => caseId ? api<CaseDetail>(`/v1/runs/${runId}/cases/${encodeURIComponent(caseId)}`) : Promise.resolve(null),
    [runId, caseId],
  );
  const metrics = useApiData(
    () => caseId ? api<CaseMetricResponse>(`/v1/runs/${runId}/cases/${encodeURIComponent(caseId)}/metrics`) : Promise.resolve(null),
    [runId, caseId],
  );
  if (!caseId) return null;
  const item = detail.data;

  return (
    <DetailDrawer open onClose={onClose} title={item ? `用例 ${shortId(item.case_id, 18)}` : caseId} subtitle={item ? `批次 ${item.batch_no} · ${formatMs(item.latency_ms)}` : "加载用例"}>
      {detail.loading ? <LoadingState /> : detail.error ? <ErrorState message={detail.error} onRetry={detail.reload} /> : item ? (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={item.execution_status} />
            {item.target_http_status ? <span className="mono text-[11px] text-muted">HTTP {item.target_http_status}</span> : null}
            {item.context_scope ? <span className="rounded bg-[#eaeef2] px-1.5 py-0.5 text-[10px] text-muted">上下文范围：{item.context_scope}</span> : null}
          </div>

          <Block title="输入">
            <LabelValue label="样本 ID" mono>{item.case_id}</LabelValue>
            <LabelValue label="问题">{item.question}</LabelValue>
            <LabelValue label="参考答案">{item.expected_output || "—"}</LabelValue>
            <div><p className="label">参考上下文</p><JsonViewer value={item.golden_context} title="标准上下文" /></div>
          </Block>

          <Block title="RAG 输出">
            <LabelValue label="实际答案">{item.actual_output || "—"}</LabelValue>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <LabelValue label="延迟" mono>{formatMs(item.latency_ms)}</LabelValue>
              <LabelValue label="HTTP 状态" mono>{item.target_http_status ?? "—"}</LabelValue>
              <LabelValue label="请求 ID" mono>{item.target_request_id || "—"}</LabelValue>
              <LabelValue label="链路 ID" mono>{item.target_trace_id || "—"}</LabelValue>
            </div>
            <JsonViewer value={item.token_usage} title="Token 用量" />
            {item.error_message ? <p className="rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">{item.error_message}</p> : null}
          </Block>

          <Block title="检索">
            <div><p className="label mb-1">证据片段</p>
              {Array.isArray(item.evidence_chunks) && item.evidence_chunks.length ? (
                <div className="space-y-2">{item.evidence_chunks.map((chunk, index) => {
                  const record = (chunk && typeof chunk === "object" ? chunk : {}) as Record<string, unknown>;
                  return (
                    <div key={index} className="rounded-md border border-line p-2.5">
                      <div className="flex flex-wrap gap-2 text-[10px] text-muted">
                        <span className="mono">片段 {String(record.chunk_id ?? record.id ?? index)}</span>
                        {record.document_id ? <span className="mono">文档 {String(record.document_id)}</span> : null}
                        {record.score !== undefined ? <span>分数 {String(record.score)}</span> : null}
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-xs leading-5">{String(record.content ?? record.text ?? record.chunk ?? JSON.stringify(record))}</p>
                    </div>
                  );
                })}</div>
              ) : <p className="text-xs text-muted">暂无证据片段</p>}
            </div>
            <div><p className="label">检索上下文</p><JsonViewer value={item.retrieval_context} title="检索上下文" /></div>
            <div><p className="label">Prompt 上下文</p><JsonViewer value={item.evidence_knowledge} title="Prompt 上下文" /></div>
            <div><p className="label">检索排序</p><JsonViewer value={item.retrieval_rankings} title="排序结果" /></div>
          </Block>

          {item.context_scope === "prompt_matched" ? <p className="rounded-md border border-warning/25 bg-warning-soft px-3 py-2 text-xs text-warning">目标返回的 Prompt 中可完整匹配部分引用片段；该内容可能不完整，且是否为实际模型输入尚待确认，不用于正式忠实度评分。</p> : null}

          <Block title="指标">
            {metrics.loading ? <LoadingState label="加载指标" /> : metrics.error ? <ErrorState message={metrics.error} onRetry={metrics.reload} /> : (
              <div className="overflow-x-auto rounded-md border border-line">
                <table className="data-table">
                  <thead><tr><th>指标</th><th>分数</th><th>状态</th><th>评审模型</th><th>理由</th></tr></thead>
                  <tbody>{(metrics.data?.items ?? []).map((metric: MetricResult) => (
                    <tr key={metric.result_id}>
                      <td className="whitespace-nowrap font-medium">{metricLabel(metric.metric_name)}</td>
                      <td><MetricValue value={metric.score} status={metric.status} /></td>
                      <td><StatusBadge status={metric.status} /></td>
                      <td className="mono text-[11px]">{metric.judge_model ?? "—"}</td>
                      <td><span className="block max-w-[420px] whitespace-pre-wrap text-[11px] leading-5 text-muted">{metric.reason || metric.error_message || "—"}</span></td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </Block>

          <Block title="原始数据">
            <JsonViewer value={item} title="用例 JSON" />
          </Block>
        </div>
      ) : null}
    </DetailDrawer>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 border-b border-line pb-1.5 text-[12px] font-semibold uppercase tracking-wide text-muted">{title}</h3>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

function LabelValue({ label, children, mono = false }: { label: string; children: ReactNode; mono?: boolean }) {
  return (
    <div>
      <p className="text-[11px] font-medium text-muted">{label}</p>
      <div className={`mt-0.5 whitespace-pre-wrap break-words text-[13px] leading-6 ${mono ? "mono" : ""}`}>{children || "—"}</div>
    </div>
  );
}
