import { useEffect, type ReactNode } from "react";
import { X } from "lucide-react";

export function DetailDrawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  width = "wide",
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  width?: "normal" | "wide";
}) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-[#1f2328]/30" onClick={onClose}>
      <aside
        className={`h-full w-full ${width === "wide" ? "max-w-4xl" : "max-w-xl"} overflow-y-auto border-l border-line bg-surface shadow-2xl`}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b border-line bg-surface px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-[15px] font-semibold text-ink">{title}</h2>
            {subtitle ? <div className="mt-1 text-xs text-muted">{subtitle}</div> : null}
          </div>
          <button type="button" className="btn btn-ghost btn-sm -mr-1" onClick={onClose} aria-label="关闭抽屉">
            <X size={16} />
          </button>
        </div>
        <div className="px-5 py-4">{children}</div>
      </aside>
    </div>
  );
}
