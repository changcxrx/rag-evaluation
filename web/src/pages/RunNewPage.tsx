import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Check, ChevronLeft, ChevronRight, CircleAlert, FlaskConical, Play } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate, metricLabel, shortId } from "../lib/format";
import type { CatalogResponse, Dataset, DatasetVersion, JudgeModelList, MetricCatalogItem, Page, RunDetail, Target } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { Field, FormGrid } from "../ui/Form";
import { ErrorState, LoadingState, PageHeader, Section, StatusBadge } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

const STEPS = ["数据集", "评测目标", "评测配置", "确认"];

const METRIC_DEFINITIONS: Record<string, string> = {
  faithfulness: "衡量生成回答中的陈述是否得到实际注入提示词的知识内容支持。",
  answer_relevancy: "衡量生成回答与用户问题的相关程度。",
  contextual_relevancy: "衡量检索上下文与用户问题的相关程度。",
  contextual_precision: "结合参考答案衡量相关检索内容是否排在前面。",
  contextual_recall: "结合参考答案衡量检索上下文对参考答案所需信息的覆盖程度。",
  answer_correctness: "衡量回答中已表达的事实、结论、参数和逻辑是否正确；遗漏不计入正确性。",
  answer_completeness: "衡量回答对问题和参考答案所要求要点的正确覆盖程度。",
  instruction_following: "衡量回答是否遵循样本中明确标注的回答约束。",
  key_facts: "衡量回答覆盖必需关键事实的比例，并检查禁用内容。",
  evidence_groups: "衡量执行返回的片段是否满足金标证据组要求。",
  expected_behavior: "根据回答中的特征判断是否符合样本标注的预期行为。",
  hit_rate_at_k: "衡量前 K 个检索结果是否至少命中一个金标片段。",
  recall_at_k: "衡量前 K 个检索结果覆盖金标片段的比例。",
  precision_at_k: "衡量前 K 个检索结果中命中金标片段的比例。",
  mrr: "根据第一个命中金标片段的排名计算倒数排名。",
  ndcg_at_k: "衡量前 K 个检索结果的排序质量，靠前的金标片段权重更高。",
};
const METRIC_CATEGORIES = [
  { label: "生成指标", names: ["faithfulness", "answer_relevancy", "answer_correctness", "answer_completeness", "instruction_following"] },
  { label: "检索指标", names: ["contextual_relevancy", "contextual_precision", "contextual_recall", "hit_rate_at_k", "recall_at_k", "precision_at_k", "mrr", "ndcg_at_k"] },
  { label: "领域指标", names: ["key_facts", "evidence_groups", "expected_behavior"] },
];


export function RunNewPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { notify } = useToast();
  const [step, setStep] = useState(0);
  const [datasetId, setDatasetId] = useState(params.get("datasetId") ?? "");
  const [versionId, setVersionId] = useState(params.get("versionId") ?? "");
  const [targetId, setTargetId] = useState(params.get("targetId") ?? "");
  const [chatId, setChatId] = useState("");
  const [metricNames, setMetricNames] = useState<string[]>([
    "faithfulness", "answer_relevancy", "contextual_relevancy",
    "contextual_precision", "contextual_recall",
  ]);
  const [judgeId, setJudgeId] = useState("");
  const [batchSize, setBatchSize] = useState(5);
  const [timeoutMs, setTimeoutMs] = useState(60000);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState("");
  const [versions, setVersions] = useState<DatasetVersion[]>([]);
  const [chats, setChats] = useState<Record<string, unknown>[]>([]);
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [loadingChats, setLoadingChats] = useState(false);
  const [chatError, setChatError] = useState("");

  const options = useApiData(async () => {
    const [datasets, targets, metrics, judges] = await Promise.all([
      api<Page<Dataset>>("/v1/datasets?page=1&page_size=100"),
      api<Page<Target>>("/v1/targets?page=1&page_size=100"),
      api<{ items: MetricCatalogItem[] }>("/v1/metrics"),
      api<JudgeModelList>("/v1/judges"),
    ]);
    return { datasets, targets, metrics, judges };
  }, []);

  const dataset = options.data?.datasets.items.find((item) => item.dataset_id === datasetId) ?? null;
  const target = options.data?.targets.items.find((item) => item.target_id === targetId) ?? null;
  const version = versions.find((item) => item.version_id === versionId) ?? null;
  const judge = options.data?.judges.items.find((item) => item.judge_model_id === judgeId) ?? null;
  const selectedChat = chats.find((chat) => String(chat.id ?? chat.chat_id ?? "") === chatId);
  const chatName = selectedChat ? String(selectedChat.name || selectedChat.title || "名称不可用") : (chatId ? "名称不可用" : "—");
  const selectedMetrics = useMemo(
    () => (options.data?.metrics.items ?? []).filter((item) => metricNames.includes(item.name)),
    [options.data, metricNames],
  );

  useEffect(() => {
    if (!judgeId && options.data?.judges.items.length) {
      setJudgeId(options.data.judges.items.find((item) => item.enabled)?.judge_model_id ?? "");
    }
  }, [options.data, judgeId]);

  useEffect(() => {
    if (!datasetId) return;
    setLoadingVersions(true);
    api<Page<DatasetVersion>>(`/v1/datasets/${datasetId}/versions?page=1&page_size=100`)
      .then((page) => {
        setVersions(page.items);
        if (!versionId && page.items.length) setVersionId(page.items[0].version_id);
      })
      .catch(() => setVersions([]))
      .finally(() => setLoadingVersions(false));
  }, [datasetId, versionId]);

  useEffect(() => {
    if (!targetId) return;
    setLoadingChats(true);
    setChatError("");
    api<CatalogResponse>(`/v1/targets/${targetId}/chats?page=1&page_size=100`)
      .then((result) => setChats(result.items))
      .catch((err) => {
        setChats([]);
        setChatError(errorMessage(err));
      })
      .finally(() => setLoadingChats(false));
  }, [targetId]);

  if (options.loading && !options.data) return <LoadingState label="加载评测配置" />;
  if (options.error || !options.data) return <ErrorState message={options.error || "无法加载配置"} onRetry={options.reload} />;

  const toggleMetric = (name: string) => {
    setMetricNames((current) => current.includes(name)
      ? current.filter((item) => item !== name)
      : [...current, name]);
  };

  const canNext = () => {
    if (step === 0) return Boolean(datasetId && versionId);
    if (step === 1) return Boolean(targetId && chatId);
    if (step === 2) return metricNames.length > 0;
    return true;
  };

  const createRun = async () => {
    setSubmitting(true);
    setFormError("");
    try {
      const run = await api<RunDetail>("/v1/runs", {
        method: "POST",
        body: JSON.stringify({
          target_id: targetId,
          chat_id: chatId,
          dataset_id: datasetId,
          version_id: versionId,
          metric_names: metricNames,
          judge_model_id: judgeId || null,
          batch_size: batchSize,
          timeout_ms: timeoutMs,
          dispatch: true,
        }),
      });
      notify("success", "评测任务已创建并派发");
      navigate(`/runs/${run.run_id}`);
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader title="新建评测" eyebrow="评测 / 新建任务"
        description="按四个步骤配置创建真实评测任务；创建后立即进入执行队列。"
        actions={<Link className="btn" to="/runs"><ChevronLeft size={14} /> 返回任务列表</Link>} />

      <div className="mb-4 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-4">
        {STEPS.map((label, index) => (
          <button key={label} type="button" onClick={() => index <= step && setStep(index)}
            className={`flex items-center gap-2 bg-surface px-3 py-2.5 text-left text-xs ${index === step ? "font-semibold text-ink" : "text-muted"}`}>
            <span className={`flex h-5 w-5 items-center justify-center rounded-full text-[10px] ${index < step ? "bg-success text-white" : index === step ? "bg-accent text-white" : "border border-line bg-[#f6f8fa]"}`}>
              {index < step ? <Check size={11} /> : index + 1}
            </span>
            {label}
          </button>
        ))}
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <Section title={STEPS[step]} description={step === 0 ? "选择数据集与只读版本。" : step === 1 ? "选择评测目标与真实会话助手。" : step === 2 ? "选择指标、评审模型与执行参数。" : "确认配置后创建真实任务。"}>
          <div className="p-5">
            {step === 0 ? (
              <div className="space-y-4">
                <Field label="数据集" required>
                  <select className="input" value={datasetId} onChange={(event) => { setDatasetId(event.target.value); setVersionId(""); }}>
                    <option value="">选择数据集</option>
                    {options.data.datasets.items.map((item) => <option key={item.dataset_id} value={item.dataset_id}>{item.name} · {item.sample_count} 条样本</option>)}
                  </select>
                </Field>
                <Field label="数据集版本" required hint={loadingVersions ? "加载版本…" : "历史版本只读；评测任务使用所选版本的冻结快照。"}>
                  <select className="input" value={versionId} onChange={(event) => setVersionId(event.target.value)} disabled={!datasetId || loadingVersions}>
                    <option value="">选择版本</option>
                    {versions.map((item) => <option key={item.version_id} value={item.version_id}>v{item.version_no} · {item.valid_rows} 条 · {item.file_name}</option>)}
                  </select>
                </Field>
                {version ? (
                  <div className="grid gap-px overflow-hidden rounded-md border border-line bg-line sm:grid-cols-3">
                    <div className="bg-surface px-3 py-2"><p className="stat-label">用例数</p><p className="mt-1 font-mono text-sm">{version.valid_rows}</p></div>
                    <div className="bg-surface px-3 py-2"><p className="stat-label">版本</p><p className="mt-1 font-mono text-sm">v{version.version_no}</p></div>
                    <div className="bg-surface px-3 py-2"><p className="stat-label">内容哈希</p><p className="mono mt-1 truncate text-[11px]" title={version.dataset_hash ?? ""}>{shortId(version.dataset_hash, 22)}</p></div>
                  </div>
                ) : <p className="text-xs text-muted">选择一个数据集后加载版本。</p>}
              </div>
            ) : null}

            {step === 1 ? (
              <div className="space-y-4">
                <Field label="评测目标" required>
                  <select className="input" value={targetId} onChange={(event) => { setTargetId(event.target.value); setChatId(""); }}>
                    <option value="">选择评测目标</option>
                    {options.data.targets.items.map((item) => <option key={item.target_id} value={item.target_id}>{item.name} · {item.health_status}</option>)}
                  </select>
                </Field>
                {target ? (
                  <div className="rounded-md border border-line bg-[#f6f8fa] px-3 py-2.5 text-xs text-muted">
                    <div className="flex flex-wrap items-center gap-2"><StatusBadge status={target.health_status} /><span className="mono">{target.adapter_name}</span><span>{target.base_url}</span></div>
                    <p className="mt-1">产品版本 {target.product_version ?? "—"} · 契约版本 {target.contract_version ?? "—"} · 超时 {target.timeout_ms} ms</p>
                  </div>
                ) : null}
                <Field label="会话助手" required hint={chatError || (loadingChats ? "加载真实助手列表…" : "来自评测目标的 /chats 接口。")}>
                  <select className="input" value={chatId} onChange={(event) => setChatId(event.target.value)} disabled={!targetId || loadingChats}>
                    <option value="">选择会话助手</option>
                    {chats.map((chat, index) => {
                      const id = String(chat.id ?? chat.chat_id ?? "");
                      return <option key={id || index} value={id}>{String(chat.name || chat.title || "名称不可用")}</option>;
                    })}
                  </select>
                </Field>
                {chatError ? <p className="rounded-md bg-warning-soft px-3 py-2 text-xs text-warning">无法读取会话助手：{chatError}</p> : null}
              </div>
            ) : null}

            {step === 2 ? (
              <div className="space-y-5">
                <div>
                  <div className="mb-2 flex items-center justify-between"><p className="label mb-0">评测指标</p><span className="text-xs text-muted">已选 {metricNames.length} 项</span></div>
                  <div className="space-y-4">
                    {[...METRIC_CATEGORIES, { label: "其他指标", names: options.data.metrics.items.filter((item) => !METRIC_CATEGORIES.some((category) => category.names.includes(item.name))).map((item) => item.name) }].map((category) => {
                      const metrics = category.names.map((name) => options.data?.metrics.items.find((item) => item.name === name)).filter((item): item is MetricCatalogItem => Boolean(item));
                      if (!metrics.length) return null;
                      return <div key={category.label}><p className="mb-2 text-xs font-semibold text-ink">{category.label}</p><div className="grid gap-2 sm:grid-cols-2">{metrics.map((metric) => {
                        const definition = METRIC_DEFINITIONS[metric.name] || metric.criteria || "暂无指标定义。";
                        return <label key={metric.name} className={`group relative flex cursor-pointer items-center gap-2 rounded-md border p-3 text-xs ${metricNames.includes(metric.name) ? "border-accent/50 bg-accent-soft/40" : "border-line hover:bg-[#f6f8fa]"}`}>
                          <input type="checkbox" checked={metricNames.includes(metric.name)} onChange={() => toggleMetric(metric.name)} aria-describedby={`metric-description-${metric.name}`} />
                          <span className="font-medium text-ink">{metricLabel(metric.name)}</span>
                          <span id={`metric-description-${metric.name}`} role="tooltip" className="pointer-events-none absolute bottom-full left-0 z-20 mb-1 hidden w-64 max-w-[85vw] rounded-md bg-ink px-3 py-2 text-xs font-normal leading-5 text-white shadow-lg group-hover:block group-focus-within:block">{definition}</span>
                        </label>;
                      })}</div></div>;
                    })}
                  </div>
                </div>
                <FormGrid>
                  <Field label="评审模型" hint={options.data.judges.items.length ? "建议选择与被测RAG助手不同的模型，避免模型评价自身产生的偏好。" : "当前工作区未配置评审模型；选择 DeepEval 指标将无法完成评分。"}>
                    <select className="input" value={judgeId} onChange={(event) => setJudgeId(event.target.value)}>
                      <option value="">不指定评审模型</option>
                      {options.data.judges.items.map((item) => <option key={item.judge_model_id} value={item.judge_model_id}>{item.name} · {item.model_name}{item.enabled ? "" : "（已禁用）"}</option>)}
                    </select>
                  </Field>
                  <Field label="批大小"><input type="number" className="input" min={1} max={50} value={batchSize} onChange={(event) => setBatchSize(Number(event.target.value))} /></Field>
                  <Field label="超时（毫秒）"><input type="number" className="input" min={1000} max={120000} value={timeoutMs} onChange={(event) => setTimeoutMs(Number(event.target.value))} /></Field>
                </FormGrid>
              </div>
            ) : null}

            {step === 3 ? (
              <div className="space-y-4">
                <div className="rounded-md border border-line">
                  {[
                    ["数据集", dataset?.name ?? "—"],
                    ["版本", version ? `v${version.version_no} · ${version.valid_rows} 条` : "—"],
                    ["评测目标", target?.name ?? "—"],
                    ["会话助手", chatName],
                    ["评测指标", selectedMetrics.map((item) => metricLabel(item.name)).join(", ") || "—"],
                    ["评审模型", judge ? `${judge.name} · ${judge.model_name}` : "未指定"],
                    ["批大小", String(batchSize)],
                    ["超时", `${timeoutMs} ms`],
                  ].map(([label, value]) => (
                    <div key={label} className="flex gap-3 border-b border-line px-3 py-2 text-xs last:border-b-0"><span className="w-24 shrink-0 text-muted">{label}</span><span className="min-w-0 break-words font-medium text-ink">{value}</span></div>
                  ))}
                </div>
                {selectedMetrics.some((item) => item.group === "deepeval") && !judgeId ? (
                  <p className="flex items-start gap-2 rounded-md border border-warning/25 bg-warning-soft px-3 py-2 text-xs leading-5 text-warning"><CircleAlert size={14} className="mt-0.5 shrink-0" />当前选择包含 DeepEval 指标，但未指定评审模型；评分结果可能为评分失败。</p>
                ) : null}
                {formError ? <p className="rounded-md border border-danger/25 bg-danger-soft px-3 py-2 text-xs text-danger">{formError}</p> : null}
              </div>
            ) : null}
          </div>
          <div className="flex items-center justify-between border-t border-line bg-[#f6f8fa] px-5 py-3">
            <button type="button" className="btn" onClick={() => setStep((value) => Math.max(0, value - 1))} disabled={step === 0}><ChevronLeft size={14} /> 上一步</button>
            {step < 3 ? (
              <button type="button" className="btn btn-primary" onClick={() => setStep((value) => Math.min(3, value + 1))} disabled={!canNext()}>下一步 <ChevronRight size={14} /></button>
            ) : (
              <button type="button" className="btn btn-primary" onClick={() => void createRun()} disabled={submitting || !canNext()}><Play size={14} />{submitting ? "创建中…" : "创建评测任务"}</button>
            )}
          </div>
        </Section>

        <div className="space-y-4">
          <Section title="任务摘要">
            <div className="space-y-3 px-4 py-3 text-xs">
              <div><p className="text-muted">数据集</p><p className="mt-0.5 font-medium">{dataset?.name ?? "未选择"}</p></div>
              <div><p className="text-muted">版本</p><p className="mt-0.5 font-mono">{version ? `v${version.version_no}` : "—"}</p></div>
              <div><p className="text-muted">评测目标</p><p className="mt-0.5 font-medium">{target?.name ?? "未选择"}</p></div>
              <div><p className="text-muted">会话助手</p><p className="mt-0.5 truncate" title={chatName}>{chatName}</p></div>
              <div><p className="text-muted">评测指标</p><p className="mt-0.5">已选 {metricNames.length} 项</p></div>
              <div><p className="text-muted">执行</p><p className="mt-0.5">创建后立即派发</p></div>
            </div>
          </Section>
          <Section title="执行说明">
            <div className="space-y-2 px-4 py-3 text-[11px] leading-5 text-muted">
              <p><FlaskConical size={12} className="mr-1 inline" />创建后由后端 Worker 调用真实 Go RAG，并写入 Case 与指标结果。</p>
              <p>失败、不适用与评分失败不会写成 0 分。</p>
              <p>页面仅提交真实 API 字段，不创建本地模拟任务。</p>
            </div>
          </Section>
          {version ? <p className="text-center text-[10px] text-muted">版本创建于 {formatDate(version.created_at)}</p> : null}
        </div>
      </div>
    </>
  );
}
