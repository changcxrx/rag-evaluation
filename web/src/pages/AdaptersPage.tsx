import { Link, useParams } from "react-router-dom";
import { api } from "../lib/api";
import type { AdapterInfo } from "../lib/adapters";
import { useApiData } from "../lib/useApi";
import { ErrorState, LoadingState, PageHeader, Section } from "../ui/Primitives";

const labels: Record<string, string> = {
  execute: "执行问答", retrieval_context: "检索上下文", prompt_context: "Prompt 上下文",
  retrieval_rankings: "检索排序", token_usage: "Token 用量", latency: "执行耗时",
  idempotency: "请求幂等", chat_snapshot: "助手快照", kb_version: "知识库版本", chunk_lookup: "片段查询",
};

export function AdaptersPage() {
  const { data, loading, error, reload } = useApiData(() => api<{items: AdapterInfo[]}>("/v1/targets/adapters/catalog"), []);
  return <>
    <PageHeader title="适配器" eyebrow="资源 / 适配器" description="查看平台已注册的适配器，选择适配器了解其契约和能力。" actions={<Link to="/targets" className="btn btn-primary">管理评测目标</Link>} />
    {loading && !data ? <LoadingState label="加载适配器" /> : error ? <ErrorState message={error} onRetry={reload} /> :
      <Section title="适配器总览" description="适配器定义如何连接一类 RAG 服务，评测目标配置具体服务。">
        {data?.items.length ? <div className="divide-y divide-line">{data.items.map((adapter) => <Link key={adapter.name} to={`/adapters/${encodeURIComponent(adapter.name)}`} className="block px-4 py-4 hover:bg-[#f6f8fa]">
          <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-medium text-accent">{adapter.display_name}</span><span className="text-xs text-accent">查看详情 →</span></div>
          <p className="mt-1 text-xs text-muted">{adapter.description}</p>
          <p className="mt-2 text-xs text-muted">类型 <span className="mono">{adapter.name}</span> · 接口契约 <span className="mono">{adapter.contract_version}</span></p>
        </Link>)}</div> : <p className="p-4 text-sm text-muted">暂无已注册的适配器。</p>}
      </Section>}
  </>;
}

export function AdapterDetailPage() {
  const { adapterName = "" } = useParams();
  const { data, loading, error, reload } = useApiData(() => api<{items: AdapterInfo[]}>("/v1/targets/adapters/catalog"), []);
  if (loading && !data) return <LoadingState label="加载适配器详情" />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  const adapter = data?.items.find((item) => item.name === adapterName);
  if (!adapter) return <><PageHeader title="适配器不存在" eyebrow={<Link to="/adapters">资源 / 适配器</Link>} /><Link to="/adapters" className="btn">返回适配器总览</Link></>;
  return <>
    <PageHeader title={adapter.display_name} eyebrow={<Link to="/adapters" className="hover:text-accent">资源 / 适配器</Link>} description={adapter.description} actions={<Link to="/adapters" className="btn">返回总览</Link>} />
    <Section title="适配器详情">
      <div className="space-y-4 p-4 text-sm">
        <div className="grid gap-3 sm:grid-cols-2"><div><p className="text-muted">适配器类型</p><p className="mono mt-1">{adapter.name}</p></div><div><p className="text-muted">接口契约</p><p className="mt-1">{adapter.contract_version}</p></div></div>
        <div><p className="text-muted">接入要求</p><p className="mt-1">{adapter.requirements}</p><p className="mt-1 text-xs text-muted">认证类型：{adapter.auth_types.join(" / ")}</p></div>
        {adapter.name === "legacy_go_chat" && adapter.contract_version === "legacy" ? <LegacyContract /> : null}
        {adapter.name === "rag_react_v1" ? <ReactContract /> : null}
        <div><p className="mb-2 font-medium">适配器能力</p><div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{Object.entries(adapter.capabilities).map(([key, value]) => <div key={key} className="rounded border border-line px-3 py-2"><span>{labels[key] ?? key}</span><span className={`ml-2 text-xs ${value.supported ? "text-success" : "text-muted"}`}>{value.supported ? "支持" : "不支持"}</span>{value.reason ? <p className="mt-1 text-xs text-muted">{value.reason}</p> : null}</div>)}</div></div>
        <p className="text-xs text-muted">实际目标的能力和连接状态请在评测目标详情中探测。新增不同协议的适配器需要开发并注册，不能仅通过页面配置完成。</p>
      </div>
    </Section>
  </>;
}

function LegacyContract() {
  const endpoints = [
    ["GET", "/api/v1/system/version", "探测产品版本信息"],
    ["GET", "/api/v1/eval-target/version", "探测 v1 接口；当前返回 200 时此适配器会拒绝使用"],
    ["GET", "/api/v1/chats?page=1&page_size=1", "探测助手目录及凭据"],
    ["GET", "/api/v1/datasets?page=1&page_size=1", "探测知识库目录及凭据"],
    ["GET", "/api/v1/chats", "获取助手列表（支持 page、page_size）"],
    ["GET", "/api/v1/chats/{chat_id}", "获取助手详情"],
    ["GET", "/api/v1/datasets", "获取知识库列表（支持 page、page_size）"],
    ["GET", "/api/v1/datasets/{kb_id}", "获取知识库详情"],
    ["POST", "/api/v1/chat/completions", "提交问题，获取答案和可选证据"],
  ];
  const request = JSON.stringify({chat_id: "<助手 ID>", session_id: "", question: "<问题>", stream: false, store_history: false, pass_all_history_messages: true, include_evidence: true}, null, 2);
  const response = JSON.stringify({code: 0, data: {answer: "<非空答案>", reference: {chunks: [{id: "<片段 ID>", content: "<片段内容>"}]}, knowledge: "<可选：Prompt 上下文>", retrieval_rankings: "<可选：检索排序>"}}, null, 2);
  return <div className="rounded-md border border-line bg-[#f6f8fa] p-4">
    <h3 className="font-semibold">接口契约详情</h3>
    <p className="mt-2 text-xs leading-5 text-muted"><span className="mono">legacy_go_chat → legacy</span> 是平台为兼容现有 Go Chat API 定义的适配器。多个评测目标可共用该适配器，目标服务需支持以下接口。</p>
    <p className="mt-3 text-xs"><strong>认证：</strong>请求头 <code>Authorization: Bearer &lt;Token&gt;</code>；两种认证类型目前均按此方式发送。HTTPS 默认校验证书。</p>
    <div className="mt-3 overflow-x-auto"><table className="data-table"><thead><tr><th>方法</th><th>路径</th><th>用途</th></tr></thead><tbody>{endpoints.map(([method, path, purpose]) => <tr key={path}><td className="mono">{method}</td><td className="mono">{path}</td><td>{purpose}</td></tr>)}</tbody></table></div>
    <p className="mt-3 text-xs leading-5 text-muted">目录和执行接口要求 HTTP 200、JSON 响应且 code 为 0；鉴权失败的 401/403、其他 HTTP 错误、空答案或以 **ERROR** 开头的答案会被视为错误。版本探测使用版本端点及目录端点判断兼容性。</p>
    <div className="mt-3 grid gap-3 lg:grid-cols-2"><div><p className="font-medium">执行请求示例</p><pre className="mt-1 overflow-x-auto rounded bg-white p-3 text-xs">{request}</pre></div><div><p className="font-medium">执行响应示例</p><pre className="mt-1 overflow-x-auto rounded bg-white p-3 text-xs">{response}</pre></div></div>
    <p className="mt-3 text-xs leading-5 text-muted">示例中的证据、上下文和排序为可选字段；缺失会影响依赖它们的指标。实际能力取决于目标返回内容。当前适配器不保证幂等、知识库版本或片段查询；Token 用量在 Legacy 能力声明中标记为不支持。</p>
  </div>;
}

function ReactContract() {
  return <div className="rounded-md border border-line bg-[#f6f8fa] p-4 text-xs leading-6">
    <h3 className="text-sm font-semibold">接口契约：rag_react_v1</h3>
    <p>本项目基于目标 RAG React Go 服务实测接口定义。账号密码通过 POST /api/v1/auth/login 登录；密码先 Base64 编码，再使用服务公开 RSA 密钥进行 PKCS#1 v1.5 加密，后续请求使用 Bearer 授权。可选用目标支持的 Token。</p>
    <p>GET /api/v1/system/version 获取版本；GET /api/v1/chats 和 /api/v1/chats/{"{chat_id}"} 获取助手；GET /api/v1/datasets 和 /api/v1/datasets/{"{kb_id}"} 获取知识库。</p>
    <p>POST /api/v1/chat/completions 接收 chat_id、question、stream=false、store_history=false、pass_all_history_messages=true、include_evidence；响应使用 code=0、data.answer 和可选 reference.chunks。</p>
    <p>实测响应未提供 knowledge 或 retrieval_rankings，依赖这些数据的指标可能不适用；目标实际能力应以探测与运行结果为准。此契约为本项目适配约定。</p>
  </div>;
}
