import { useState, type FormEvent } from "react";
import { BrainCircuit, Pencil, PlugZap, Plus, Search, Trash2 } from "lucide-react";

import { api, errorMessage } from "../lib/api";
import { formatDate } from "../lib/format";
import type { JudgeModel, JudgeModelList, JudgeTestResult } from "../lib/types";
import { useApiData } from "../lib/useApi";
import { DataTable, type Column } from "../ui/DataTable";
import { Field, FormActions, FormGrid } from "../ui/Form";
import { ConfirmDialog, Modal } from "../ui/Modal";
import { ErrorState, PageHeader, Section, StatusBadge } from "../ui/Primitives";
import { useToast } from "../ui/Toast";

type ModalMode = "create" | "edit" | null;

export function ModelsPage() {
  const { notify } = useToast();
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<ModalMode>(null);
  const [editing, setEditing] = useState<JudgeModel | null>(null);
  const [confirm, setConfirm] = useState<JudgeModel | null>(null);
  const [busy, setBusy] = useState(false);
  const [testingId, setTestingId] = useState("");
  const [formError, setFormError] = useState("");

  const { data, loading, error, reload } = useApiData(
    () => api<JudgeModelList>(`/v1/judges${query ? `?query=${encodeURIComponent(query)}` : ""}`),
    [query],
  );

  const openCreate = () => {
    setEditing(null);
    setFormError("");
    setMode("create");
  };

  const openEdit = (model: JudgeModel) => {
    setEditing(model);
    setFormError("");
    setMode("edit");
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const maxTokens = String(form.get("max_tokens") ?? "").trim();
    const body: Record<string, unknown> = {
      name: String(form.get("name") ?? "").trim(),
      provider: String(form.get("provider") ?? "openai-compatible").trim(),
      base_url: String(form.get("base_url") ?? "").trim(),
      model_name: String(form.get("model_name") ?? "").trim(),
      params: {
        temperature: Number(form.get("temperature") ?? 0),
        max_tokens: maxTokens ? Number(maxTokens) : null,
        timeout: Number(form.get("timeout") ?? 120),
      },
      enabled: form.get("enabled") === "on",
    };
    const apiKey = String(form.get("api_key") ?? "").trim();
    if (apiKey) body.api_key = apiKey;
    if (mode === "edit" && form.get("clear_api_key") === "on") body.clear_api_key = true;

    setBusy(true);
    setFormError("");
    try {
      if (mode === "create") {
        await api<JudgeModel>("/v1/judges", { method: "POST", body: JSON.stringify(body) });
        notify("success", "大模型已创建");
      } else if (editing) {
        await api<JudgeModel>(`/v1/judges/${editing.judge_model_id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        notify("success", "大模型配置已更新");
      }
      setMode(null);
      reload();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const testConnection = async (model: JudgeModel) => {
    setTestingId(model.judge_model_id);
    try {
      const result = await api<JudgeTestResult>(`/v1/judges/${model.judge_model_id}/test`, {
        method: "POST",
      });
      notify("success", `连接成功 · ${result.model} · ${result.latency_ms} ms`);
    } catch (err) {
      notify("error", errorMessage(err));
    } finally {
      setTestingId("");
    }
  };

  const remove = async () => {
    if (!confirm) return;
    setBusy(true);
    try {
      await api<void>(`/v1/judges/${confirm.judge_model_id}`, { method: "DELETE" });
      notify("success", "大模型已删除");
      setConfirm(null);
      reload();
    } catch (err) {
      notify("error", errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const columns: Column<JudgeModel>[] = [
    {
      key: "name",
      header: "名称",
      render: (model) => (
        <div className="flex items-center gap-2">
          <BrainCircuit size={15} className="shrink-0 text-muted" />
          <div className="min-w-0">
            <div className="font-medium text-ink">{model.name}</div>
          </div>
        </div>
      ),
      sortValue: (model) => model.name,
    },
    {
      key: "model",
      header: "模型",
      render: (model) => <span className="mono">{model.model_name}</span>,
      sortValue: (model) => model.model_name,
    },
    {
      key: "base_url",
      header: "基础 URL",
      render: (model) => (
        <span className="mono block max-w-[320px] truncate text-muted" title={model.base_url}>
          {model.base_url}
        </span>
      ),
    },
    {
      key: "key",
      header: "API Key",
      render: (model) => (
        <span className={model.has_api_key ? "text-success" : "text-muted"}>
          {model.has_api_key ? "已配置" : "未配置"}
        </span>
      ),
    },
    {
      key: "status",
      header: "状态",
      render: (model) => (
        <StatusBadge
          status={model.enabled ? "completed" : "disabled"}
          label={model.enabled ? "已启用" : "已停用"}
        />
      ),
      sortValue: (model) => (model.enabled ? 1 : 0),
    },
    {
      key: "updated",
      header: "更新时间",
      render: (model) => <span className="text-muted">{formatDate(model.updated_at)}</span>,
      sortValue: (model) => model.updated_at ?? "",
    },
    {
      key: "actions",
      header: "",
      render: (model) => (
        <div className="flex justify-end gap-1">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            title={model.enabled ? "测试连接" : "请先启用后再测试连接"}
            disabled={!model.enabled || testingId === model.judge_model_id}
            onClick={() => void testConnection(model)}
          >
            <PlugZap size={13} className={testingId === model.judge_model_id ? "animate-pulse" : ""} />
          </button>
          <button type="button" className="btn btn-ghost btn-sm" title="编辑" onClick={() => openEdit(model)}>
            <Pencil size={13} />
          </button>
          <button type="button" className="btn btn-ghost btn-sm text-danger" title="删除" onClick={() => setConfirm(model)}>
            <Trash2 size={13} />
          </button>
        </div>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="大模型"
        eyebrow="资源 / 大模型"
        description="配置 OpenAI-compatible 大模型，作为评测任务的评审模型；API Key 仅在后端加密保存。"
        actions={
          <button type="button" className="btn btn-primary" onClick={openCreate}>
            <Plus size={14} /> 新建大模型
          </button>
        }
      />
      <Section>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
          <form
            className="relative w-full max-w-sm"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(search.trim());
            }}
          >
            <Search size={14} className="pointer-events-none absolute left-3 top-2.5 text-muted" />
            <input
              className="input pl-9"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索名称、模型或地址，回车"
            />
          </form>
          <span className="text-xs text-muted">共 {data?.total ?? 0} 个大模型</span>
        </div>
        {error ? <ErrorState message={error} onRetry={reload} /> : (
          <DataTable
            rows={data?.items ?? []}
            columns={columns}
            rowKey={(model) => model.judge_model_id}
            loading={loading}
            emptyTitle="暂无大模型"
            emptyDescription="配置大模型后，创建评测任务时即可在“评审模型”中选择。"
            emptyAction={
              <button type="button" className="btn btn-primary btn-sm" onClick={openCreate}>创建大模型</button>
            }
          />
        )}
      </Section>

      <Modal
        open={mode !== null}
        onClose={() => setMode(null)}
        title={mode === "create" ? "新建大模型" : "编辑大模型"}
        description="填写 OpenAI-compatible 接口地址与模型名。API Key 不会回显，留空表示不配置或保持原值。"
        size="lg"
        footer={(
          <>
            <button type="button" className="btn" onClick={() => setMode(null)}>取消</button>
            <button type="submit" form="judge-model-form" className="btn btn-primary" disabled={busy}>
              {busy ? "保存中…" : "保存"}
            </button>
          </>
        )}
      >
        <form id="judge-model-form" key={`${mode}-${editing?.judge_model_id ?? "new"}`} onSubmit={(event) => void save(event)}>
          <FormGrid>
            <Field label="名称" required hint="用于在评审模型下拉框中识别。">
              <input name="name" className="input" required maxLength={128} defaultValue={editing?.name ?? ""} autoFocus />
            </Field>
            <Field label="提供方" required hint="当前仅支持 OpenAI-compatible 协议。">
              <select name="provider" className="input" defaultValue={editing?.provider ?? "openai-compatible"}>
                <option value="openai-compatible">openai-compatible</option>
                {editing && editing.provider !== "openai-compatible" ? (
                  <option value={editing.provider}>{editing.provider}</option>
                ) : null}
              </select>
            </Field>
            <div className="sm:col-span-2">
              <Field label="基础 URL" required hint="可填 .../v1，也可直接填 .../chat/completions。">
                <input name="base_url" type="url" className="input mono" required maxLength={512} placeholder="https://api.example.com/v1" defaultValue={editing?.base_url ?? ""} />
              </Field>
            </div>
            <Field label="模型名称" required>
              <input name="model_name" className="input mono" required maxLength={128} placeholder="gpt-4o-mini" defaultValue={editing?.model_name ?? ""} />
            </Field>
            <Field label="API Key" hint={editing?.has_api_key ? "已配置；留空保持不变，勾选下方可清除。" : "可选；本地模型可留空。"}>
              <input name="api_key" type="password" className="input" maxLength={4096} autoComplete="new-password" />
            </Field>
            <Field label="温度" hint="0–2，越高越发散；评审建议 0。">
              <input name="temperature" type="number" className="input" min={0} max={2} step={0.1} defaultValue={editing?.params?.temperature ?? 0} />
            </Field>
            <Field label="最大 Token 数" hint="留空表示使用服务端默认值。">
              <input name="max_tokens" type="number" className="input" min={1} max={200000} defaultValue={editing?.params?.max_tokens ?? ""} />
            </Field>
            <Field label="超时（秒）" hint="单次评审调用超时。">
              <input name="timeout" type="number" className="input" min={1} max={600} step={1} defaultValue={editing?.params?.timeout ?? 120} />
            </Field>
            <div className="flex flex-col justify-end gap-2 pb-1">
              <label className="flex items-center gap-2 text-[13px] text-ink">
                <input type="checkbox" name="enabled" defaultChecked={editing?.enabled ?? true} /> 启用
              </label>
              {editing?.has_api_key ? (
                <label className="flex items-center gap-2 text-[13px] text-danger">
                  <input type="checkbox" name="clear_api_key" /> 清除已有 API Key
                </label>
              ) : null}
            </div>
          </FormGrid>
          {formError ? <p className="mt-3 rounded-md border border-danger/25 bg-danger-soft px-3 py-2 text-xs text-danger">{formError}</p> : null}
          <FormActions><span /></FormActions>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(confirm)}
        onClose={() => setConfirm(null)}
        onConfirm={() => void remove()}
        title="删除大模型"
        confirmLabel="删除"
        danger
        busy={busy}
      >
        确认删除 <span className="font-semibold">{confirm?.name}</span>？已创建的评测任务保留历史快照，不受影响。
      </ConfirmDialog>
    </>
  );
}
