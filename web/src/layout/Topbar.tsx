import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ChevronRight, Menu, Search } from "lucide-react";
import { api } from "../lib/api";
import { useApiData } from "../lib/useApi";
import { GlobalSearch } from "./GlobalSearch";

const sections: Record<string, string> = {
  runs: "评测任务", comparisons: "版本对比", models: "大模型", datasets: "数据集",
  adapters: "适配器", targets: "评测目标",
};

export function Topbar({ onMenu }: { onMenu: () => void }) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [, section, detail] = useLocation().pathname.split("/");
  const { data, error, reload } = useApiData(() => api<{ status: string }>("/healthz"), []);
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (event.isComposing || document.querySelector("dialog[open], [role=dialog]")) return;
      if ((event.target as HTMLElement)?.closest("input,textarea,select,[contenteditable]")) return;
      if (event.key === "/" || ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k")) {
        event.preventDefault();
        setSearchOpen(true);
      }
    };
    const timer = window.setInterval(() => { if (!document.hidden) reload(); }, 60000);
    window.addEventListener("keydown", key);
    return () => { window.removeEventListener("keydown", key); window.clearInterval(timer); };
  }, [reload]);
  const ok = !error && data?.status === "ok";
  return (
    <>
      <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line bg-white px-4 sm:px-6 lg:px-7">
        <button className="md:hidden" type="button" aria-label="展开导航" onClick={onMenu}><Menu size={20} /></button>
        <nav aria-label="当前位置" className="mr-auto flex min-w-0 items-center gap-2 text-sm">
          <Link className="hidden text-muted hover:text-accent sm:inline" to="/">工作空间</Link>
          <ChevronRight size={14} className="hidden text-slate-400 sm:block" />
          <Link className="truncate font-medium" to={section ? "/" + section : "/"}>{sections[section] ?? "工作台"}</Link>
          {detail && <span className="hidden items-center gap-2 text-muted lg:flex"><ChevronRight size={14}/>{detail === "new" ? "新建评测" : "详情"}</span>}
        </nav>
        <button type="button" aria-label="搜索数据集和评测目标" className="flex h-9 items-center gap-2 rounded-lg border border-line bg-[#f8fafe] px-2.5 text-[13px] text-muted hover:border-accent sm:w-60" onClick={() => setSearchOpen(true)}>
          <Search size={16} /><span className="hidden sm:block">搜索数据集、评测目标</span>
          <kbd className="kbd ml-auto hidden bg-white sm:block">/</kbd>
        </button>
        <button onClick={reload} title="检查 API、数据库、缓存与对象存储" className="flex shrink-0 items-center gap-2 text-xs text-muted sm:ml-2">
          <span className={`h-2 w-2 rounded-full ring-4 ${ok ? "bg-emerald-500 ring-emerald-50" : error ? "bg-danger ring-danger-soft" : "bg-slate-400 ring-slate-100"}`}/>
          {error ? "服务异常" : ok ? "服务正常" : "检查中"}
        </button>
      </header>
      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
    </>
  );
}
