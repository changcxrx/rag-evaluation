import { NavLink } from "react-router-dom";
import {
  BrainCircuit,
  PanelLeftClose,
  PanelLeftOpen,
  Database,
  ClipboardList,
  GitCompareArrows,
  LayoutDashboard,
  PlugZap,
  Server,
  type LucideIcon,
} from "lucide-react";

const GROUPS: { label: string; items: { to: string; label: string; icon: LucideIcon; end?: boolean }[] }[] = [
  {
    label: "",
    items: [{ to: "/", label: "工作台", icon: LayoutDashboard, end: true }],
  },
  {
    label: "评测",
    items: [
      { to: "/runs", label: "评测任务", icon: ClipboardList },
      { to: "/comparisons", label: "版本对比", icon: GitCompareArrows },
    ],
  },
  {
    label: "资源",
    items: [
      { to: "/models", label: "大模型", icon: BrainCircuit },
      { to: "/datasets", label: "数据集", icon: Database },
      { to: "/adapters", label: "适配器", icon: PlugZap },
      { to: "/targets", label: "评测目标", icon: Server },
    ],
  },
];

export function Sidebar({ collapsed, onToggle, mobile = false }: { collapsed: boolean; onToggle: () => void; mobile?: boolean }) {
  return (
    <aside
      className={`flex h-full flex-col border-r border-line bg-white ${collapsed ? "w-[68px]" : "w-[212px]"}`}
    >
      <NavLink
        to="/"
        aria-label="RAG 评测平台"
        className="flex h-16 shrink-0 items-center justify-center gap-2 whitespace-nowrap text-[17px] font-bold tracking-tight text-ink"
      >
        <span className="text-[21px] font-extrabold tracking-[-0.055em] text-accent">RAG</span>
        {!collapsed && "评测平台"}
      </NavLink>

      <nav className="scroll-thin flex-1 overflow-y-auto px-3 py-5">
        {GROUPS.map((group) => (
          <div key={group.label || "main"} className="mb-7">
            {group.label && !collapsed ? (
              <p className="mb-2 px-3 text-xs font-medium tracking-wider text-muted">{group.label}</p>
            ) : null}
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={Boolean(item.end)}
                    aria-label={item.label}
                    title={collapsed ? item.label : undefined}
                    className={({ isActive }) =>
                      `flex h-[42px] items-center gap-3 rounded-lg px-3 text-sm transition-colors ${
                        isActive
                          ? "bg-accent-soft font-semibold text-accent"
                          : "text-[#4b5871] hover:bg-canvas hover:text-ink hover:text-ink"
                      } ${collapsed ? "justify-center" : ""}`
                    }
                  >
                    <Icon size={18} strokeWidth={1.85} className="shrink-0" />
                    {collapsed ? null : <span className="truncate">{item.label}</span>}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {!mobile && <div className="mx-3 border-t border-line py-3">
        <button
          type="button"
          className={`btn btn-ghost w-full text-muted ${collapsed ? "px-0" : "justify-start"}`}
          onClick={onToggle}
          title={collapsed ? "展开侧边栏" : "收起侧边栏"}
        >
          {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}
          {collapsed ? null : <span>收起侧边栏</span>}
        </button>
      </div>}
    </aside>
  );
}
