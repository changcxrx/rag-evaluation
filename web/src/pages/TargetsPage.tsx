import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Plus, Search, Server } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate } from "../lib/format";
import type { Page, Target } from "../lib/types";
import type { AdapterInfo } from "../lib/adapters";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { Field, FormActions, FormGrid } from "../ui/Form";
import { Modal } from "../ui/Modal";
import { ErrorState, PageHeader, Pagination, Section, StatusBadge } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

export function TargetsPage() {
  const { notify } = useToast();
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");
  const [authType, setAuthType] = useState("legacy_api_token");
  const [adapterName, setAdapterName] = useState("");

  const { data, loading, error, reload } = useApiData(
    () => api<Page<Target>>(`/v1/targets?page=${page}&page_size=20&query=${encodeURIComponent(query)}`),
    [page, query],
  );

  const adapters = useApiData(() => api<{items: AdapterInfo[]}>("/v1/targets/adapters/catalog"), []);

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = {
      name: String(form.get("name") ?? "").trim(),
      description: String(form.get("description") ?? "").trim() || null,
      base_url: String(form.get("base_url") ?? "").trim(),
      adapter_name: String(form.get("adapter_name") ?? "legacy_go_chat"),
      auth_type: String(form.get("auth_type") ?? "legacy_api_token"),
      token: authType === "username_password" ? JSON.stringify({ email: String(form.get("email") ?? "").trim(), password: String(form.get("token") ?? "") }) : String(form.get("token") ?? ""),
      verify_tls: form.get("verify_tls") === "on",
      timeout_ms: Number(form.get("timeout_ms") ?? 60000),
      max_concurrency: Number(form.get("max_concurrency") ?? 4),
    };
    setBusy(true);
    setFormError("");
    try {
      await api<Target>("/v1/targets", { method: "POST", body: JSON.stringify(body) });
      notify("success", "评测目标已创建");
      setOpen(false);
      reload();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const columns: Column<Target>[] = [
    {
      key: "name",
      header: "目标名称",
      render: (item) => (
        <Link to={`/targets/${item.target_id}`} className="block">
          <span className="flex items-center gap-2 font-medium text-ink hover:text-accent"><Server size={14} className="text-muted" />{item.name}</span>
        </Link>
      ),
      sortValue: (item) => item.name,
    },
    { key: "adapter", header: "适配器", render: (item) => <span className="mono">{item.adapter_name ?? "—"}</span> },
    { key: "url", header: "基础 URL", render: (item) => <span className="mono block max-w-[300px] truncate" title={item.base_url}>{item.base_url}</span> },
    { key: "status", header: "状态", render: (item) => <StatusBadge status={item.enabled ? item.health_status : "disabled"} /> },
    { key: "version", header: "版本", render: (item) => <span className="text-muted">{item.product_version ?? item.contract_version ?? "—"}</span> },
    { key: "created", header: "创建时间", render: (item) => <span className="text-muted">{formatDate(item.created_at)}</span>, sortValue: (item) => item.created_at },
  ];

  return (
    <>
      <PageHeader
        title="评测目标"
        eyebrow="资源 / 评测目标"
        description="配置被测 RAG 服务的连接信息。评测平台通过适配器访问目标服务。"
        actions={<button type="button" className="btn btn-primary" onClick={() => { setFormError(""); setAdapterName(""); setAuthType("legacy_api_token"); setOpen(true); }}><Plus size={14} /> 新建评测目标</button>}
      />
      <Section>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
          <form className="relative w-full max-w-sm" onSubmit={(event) => { event.preventDefault(); setPage(1); setQuery(search.trim()); }}>
            <Search size={14} className="pointer-events-none absolute left-3 top-2.5 text-muted" />
            <input className="input pl-9" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索评测目标名称" />
          </form>
          <span className="text-xs text-muted">共 {data?.total ?? 0} 个评测目标</span>
        </div>
        {error ? <ErrorState message={error} onRetry={reload} /> : (
          <DataTable
            rows={data?.items ?? []}
            columns={columns}
            rowKey={(item) => item.target_id}
            loading={loading}
            emptyTitle="暂无评测目标"
            emptyDescription="配置基础 URL、适配器与凭据后，即可测试连接。"
            emptyAction={<button type="button" className="btn btn-primary btn-sm" onClick={() => setOpen(true)}>创建评测目标</button>}
            footer={data ? <Pagination page={data.page} pages={data.pages} total={data.total} onChange={setPage} /> : null}
          />
        )}
      </Section>

      <Modal open={open} onClose={() => setOpen(false)} title="新建评测目标" description="凭据只提交到评测平台，并在后端加密保存；前端不会回显明文。" size="lg"
        footer={<><button type="button" className="btn" onClick={() => setOpen(false)}>取消</button><button type="submit" form="target-create-form" className="btn btn-primary" disabled={busy}>{busy ? "保存中…" : "创建评测目标"}</button></>}>
        <form id="target-create-form" onSubmit={(event) => void create(event)}>
          <FormGrid>
            <Field label="目标名称" required><input name="name" className="input" required maxLength={128} autoFocus /></Field>
            <Field label="适配器类型" required><select name="adapter_name" className="input" required value={adapterName} onChange={(event) => { const name = event.target.value; setAdapterName(name); setAuthType(adapters.data?.items.find((item) => item.name === name)?.auth_types[0] ?? "legacy_api_token"); }}><option value="" disabled>{adapters.error ? "加载失败，请刷新页面" : "请选择适配器"}</option>{adapters.data?.items.map((item) => <option key={item.name} value={item.name}>{item.display_name} ({item.name})</option>)}</select></Field>
            <div className="sm:col-span-2"><Field label="基础 URL" required hint="例如 http://127.0.0.1:9384"><input name="base_url" className="input mono" required placeholder="http://host:port" /></Field></div>
            <Field label="认证方式"><select name="auth_type" className="input" value={authType} onChange={(event) => setAuthType(event.target.value)}>{(adapters.data?.items.find((item) => item.name === adapterName)?.auth_types ?? ["legacy_api_token"]).map((type) => <option key={type} value={type}>{type === "username_password" ? "账号密码（RAG React）" : type}</option>)}</select></Field>
            {authType === "username_password" ? <Field label="登录邮箱" required><input name="email" type="email" className="input" required /></Field> : null}
            <Field label={authType === "username_password" ? "登录密码" : "凭据 Token"} required hint="敏感字段，创建后仅显示指纹。"><input name="token" type="password" className="input" required autoComplete="new-password" /></Field>
            <Field label="超时（毫秒）"><input name="timeout_ms" type="number" className="input" defaultValue={60000} min={1000} max={120000} /></Field>
            <Field label="最大并发"><input name="max_concurrency" type="number" className="input" defaultValue={4} min={1} max={64} /></Field>
            <div className="sm:col-span-2"><Field label="描述"><textarea name="description" className="textarea" maxLength={512} /></Field></div>
            <label className="flex items-center gap-2 text-[13px] text-ink sm:col-span-2"><input type="checkbox" name="verify_tls" defaultChecked /> 校验 TLS 证书</label>
          </FormGrid>
          {formError ? <p className="mt-3 rounded-md border border-danger/25 bg-danger-soft px-3 py-2 text-xs text-danger">{formError}</p> : null}
          <FormActions><span /></FormActions>
        </form>
      </Modal>
    </>
  );
}
