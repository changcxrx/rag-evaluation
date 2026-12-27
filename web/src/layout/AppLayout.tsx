import { Suspense, useEffect, useRef, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { LoadingState } from "../ui/Primitives";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

export function AppLayout() {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("sidebar-collapsed") === "true");
  const drawer = useRef<HTMLDialogElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    drawer.current?.close();
    window.scrollTo(0, 0);
  }, [pathname]);

  function toggle() {
    localStorage.setItem("sidebar-collapsed", String(!collapsed));
    setCollapsed(!collapsed);
  }

  return (
    <div className="min-h-screen bg-canvas">
      <div className="fixed inset-y-0 left-0 z-30 hidden md:block">
        <Sidebar collapsed={collapsed} onToggle={toggle} />
      </div>
      <dialog ref={drawer} aria-label="导航" className="fixed inset-y-0 left-0 m-0 h-dvh max-h-none backdrop:bg-ink/30"
        onClick={(event) => {
          if (event.target === event.currentTarget || (event.target as Element).closest("a")) drawer.current?.close();
        }}>
        <Sidebar collapsed={false} onToggle={toggle} mobile />
      </dialog>
      <div className={`min-w-0 ${collapsed ? "md:ml-[68px]" : "md:ml-[212px]"}`}>
        <Topbar onMenu={() => drawer.current?.showModal()} />
        <main className="min-w-0 px-4 py-5 sm:px-6 lg:p-7">
          <div className="mx-auto max-w-[1480px]">
            <Suspense fallback={<LoadingState />}><Outlet /></Suspense>
          </div>
        </main>
      </div>
    </div>
  );
}
