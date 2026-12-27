import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, MessageSquare, RefreshCw, Server, Wifi } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate, shortId } from "../lib/format";
import type { CatalogResponse, ProbeResult, Target } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { DetailDrawer } from "../ui/DetailDrawer";
import { JsonViewer } from "../ui/JsonViewer";
import { EmptyState, ErrorState, KeyValue, LoadingState, PageHeader, Section, StatusBadge, Tabs } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

type Tab = "overview" | "chats" | "kbs" | "capabilities";

export function TargetDetailPage() {
  const { targetId = "" } = useParams();
  const { notify } = useToast();
  const [tab, setTab] = useState<Tab>("overview");
  const [probe, setProbe] = useState<ProbeResult | null>(null);
  const [probing, setProbing] = useState(false);
  const [selected, setSelected] = useState<Record<string, unknown> | null>(null);
  const [selectedKind, setSelectedKind] = useState("");

  const { data: target, loading, error, reload } = useApiData(
    () => api<Target>(`/v1/targets/${targetId}`),
    [targetId],
  );
  const chats = useApiData(
    () => tab === "chats" ? api<CatalogResponse>(`/v1/targets/${targetId}/chats?page=1&page_size=100`) : Promise.resolve(null),
    [targetId, tab],
  );
  const kbs = useApiData(
    () => tab === "kbs" ? api<CatalogResponse>(`/v1/targets/${targetId}/kbs?page=1&page_size=100`) : Promise.resolve(null),
    [targetId, tab],
  );

  if (loading && !target) return <LoadingState label="加载评测目标" />;
  if (error || !target) return <ErrorState message={error || "评测目标不存在"} onRetry={reload} />;

  const runProbe = async (deep: boolean) => {
    setProbing(true);
    try {
      const result = await api<ProbeResult>(`/v1/targets/${targetId}/${deep ? "probe" : "test"}`, { method: "POST" });
      setProbe(result);
      notify(result.error ? "warning" : "success", result.error || `连接${deep ? "探测" : "测试"}完成：${result.health_status}`);
      reload();
    } catch (err) {
      notify("error", errorMessage(err));
    } finally {
      setProbing(false);
    }
  };

  const catalog = (result: CatalogResponse | null, kind: string) => {
    if (!result) return null;
    if (!result.items.length) return <EmptyState compact title={`暂无 ${kind}`} description="评测目标返回空列表。" />;
    return (
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead><tr><th>ID</th><th>名称 / 标题</th><th>详情</th><th></th></tr></thead>
          <tbody>
            {result.items.map((item, index) => (
              <tr key={String(item.id ?? item.chat_id ?? item.kb_id ?? index)}>
                <td className="mono">{shortId(String(item.id ?? item.chat_id ?? item.kb_id ?? `#${index}`), 18)}</td>
                <td>{String(item.name ?? item.title ?? item.chat_name ?? item.kb_name ?? "—")}</td>
                <td><span className="block max-w-[520px] truncate text-muted">{String(item.description ?? item.doc_count ?? "")}</span></td>
                <td className="text-right"><button type="button" className="btn btn-sm" onClick={() => { setSelected(item); setSelectedKind(kind); }}>查看</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  return (
    <>
      <PageHeader
        eyebrow={<Link to="/targets" className="inline-flex items-center gap-1 hover:text-accent"><ArrowLeft size={12} /> 评测目标</Link>}
        title={<span className="flex items-center gap-2"><Server size={18} className="text-muted" />{target.name}</span>}
        description={target.description || target.base_url}
        actions={
          <>
            <button type="button" className="btn" onClick={() => void runProbe(false)} disabled={probing}><Wifi size={14} />{probing ? "测试中…" : "测试连接"}</button>
            <button type="button" className="btn" onClick={() => void runProbe(true)} disabled={probing}><RefreshCw size={14} /> 探测</button>
            <Link className="btn btn-primary" to={`/runs/new?targetId=${target.target_id}`}>新建评测</Link>
          </>
        }
      />
      {probe ? (
        <div className={`mb-4 rounded-md border px-4 py-3 text-xs ${probe.error ? "border-danger/25 bg-danger-soft text-danger" : "border-success/25 bg-success-soft text-success"}`}>
          <span className="font-semibold">{probe.health_status}</span> · {probe.adapter_name} / {probe.contract_version}
          {probe.product_version ? ` · ${probe.product_version}` : ""}{probe.error ? ` · ${probe.error}` : ""}
        </div>
      ) : null}

      <div className="card overflow-hidden">
        <Tabs value={tab} onChange={setTab} tabs={[
          { value: "overview", label: "概览" },
          { value: "chats", label: "会话助手" },
          { value: "kbs", label: "知识库" },
          { value: "capabilities", label: "能力声明" },
        ]} />
        {tab === "overview" ? (
          <div className="grid gap-6 p-5 lg:grid-cols-[1.4fr_1fr]">
            <div>
              <h3 className="section-title mb-2">连接配置</h3>
              <dl className="grid grid-cols-2 gap-x-6">
                <KeyValue label="目标 ID" mono>{target.target_id}</KeyValue>
                <KeyValue label="适配器" mono>{target.adapter_name ?? "—"}</KeyValue>
                <KeyValue label="基础 URL" mono>{target.base_url}</KeyValue>
                <KeyValue label="认证方式">{target.auth_type}</KeyValue>
                <KeyValue label="健康状态"><StatusBadge status={target.health_status} /></KeyValue>
                <KeyValue label="启用状态"><StatusBadge status={target.enabled ? "completed" : "disabled"} label={target.enabled ? "已启用" : "已停用"} /></KeyValue>
                <KeyValue label="产品版本">{target.product_version ?? "—"}</KeyValue>
                <KeyValue label="API 契约">{target.contract_version ?? "—"}</KeyValue>
                <KeyValue label="超时">{target.timeout_ms} ms</KeyValue>
                <KeyValue label="最大并发">{target.max_concurrency}</KeyValue>
                <KeyValue label="凭据指纹">{target.credential_fingerprint ? shortId(target.credential_fingerprint, 20) : "—"}</KeyValue>
                <KeyValue label="最近探测">{formatDate(target.last_probe_at)}</KeyValue>
              </dl>
              {target.last_probe_error ? <p className="mt-3 rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">{target.last_probe_error}</p> : null}
            </div>
            <div className="rounded-md border border-line bg-[#f6f8fa] p-4">
              <h3 className="section-title">评测接入</h3>
              <p className="mt-2 text-xs leading-6 text-muted">可通过上方操作刷新会话助手和知识库列表。创建评测任务时，选择要使用的会话助手。</p>
              <div className="mt-4 flex flex-wrap gap-2">
                <button type="button" className="btn btn-sm" onClick={() => setTab("chats")}><MessageSquare size={13} /> 会话助手</button>
                <button type="button" className="btn btn-sm" onClick={() => setTab("kbs")}>知识库</button>
              </div>
            </div>
          </div>
        ) : null}
        {tab === "chats" ? (
          <div>{chats.error ? <ErrorState message={chats.error} onRetry={chats.reload} /> : chats.loading ? <LoadingState /> : catalog(chats.data, "会话助手")}</div>
        ) : null}
        {tab === "kbs" ? (
          <div>{kbs.error ? <ErrorState message={kbs.error} onRetry={kbs.reload} /> : kbs.loading ? <LoadingState /> : catalog(kbs.data, "知识库")}</div>
        ) : null}
        {tab === "capabilities" ? (
          <div className="p-5">{target.capabilities ? <JsonViewer value={target.capabilities} title="能力声明" collapsed={false} /> : <EmptyState compact title="暂无能力声明" description="探测成功后由评测目标返回。" />}</div>
        ) : null}
      </div>

      <DetailDrawer open={Boolean(selected)} onClose={() => setSelected(null)} title={selected ? String(selected.name ?? selected.title ?? selected.id ?? "详情") : ""} subtitle={selectedKind}>
        <JsonViewer value={selected} title={`${selectedKind} 原始响应`} collapsed={false} />
      </DetailDrawer>

      <Section className="mt-4" title="运行快照" description="每次创建评测任务会冻结该目标的配置与版本。">
        <div className="grid grid-cols-2 gap-px bg-line md:grid-cols-4">
          <div className="bg-surface px-4 py-3"><p className="stat-label">构建版本</p><p className="mono mt-1 text-[12px]">{target.build_version ?? "—"}</p></div>
          <div className="bg-surface px-4 py-3"><p className="stat-label">Git 提交</p><p className="mono mt-1 text-[12px]">{shortId(target.git_commit, 14)}</p></div>
          <div className="bg-surface px-4 py-3"><p className="stat-label">创建时间</p><p className="mt-1 text-[12px]">{formatDate(target.created_at)}</p></div>
          <div className="bg-surface px-4 py-3"><p className="stat-label">更新时间</p><p className="mt-1 text-[12px]">{formatDate(target.updated_at)}</p></div>
        </div>
      </Section>
    </>
  );
}
