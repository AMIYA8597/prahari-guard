"use client";

import { ChevronLeft, ChevronRight, ShieldCheck, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { NAV_SECTIONS } from "./nav-config";
import { hasPermission } from "@/lib/permissions/rbac";
import { cn } from "@/lib/utils/cn";

export function AppSidebar({
  permissions,
  collapsed,
  onToggleCollapse,
  mobileOpen,
  onCloseMobile,
}: {
  permissions: readonly string[];
  collapsed: boolean;
  onToggleCollapse: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}) {
  const pathname = usePathname();

  const navBody = (
    <div className="flex h-full flex-col bg-[#0b2545] text-slate-100">
      <div className="flex h-14 items-center justify-between border-b border-slate-700/70 px-3">
        <Link href="/dashboard" className="flex items-center gap-2.5 overflow-hidden" onClick={onCloseMobile}>
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-teal-500/20 text-teal-300 border border-teal-400/30">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
          </div>
          {!collapsed && (
            <div className="truncate">
              <span className="text-sm font-bold tracking-wide text-white">PRAHARI</span>
              <p className="text-[10px] text-slate-300 truncate">Fraud Risk Console</p>
            </div>
          )}
        </Link>

        <button
          type="button"
          onClick={onToggleCollapse}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="hidden lg:inline-flex rounded p-1 text-slate-300 hover:bg-slate-800 hover:text-white cursor-pointer"
        >
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
        </button>

        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation menu"
          className="lg:hidden rounded p-1 text-slate-300 hover:bg-slate-800 hover:text-white cursor-pointer"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <nav aria-label="Primary navigation" className="flex-1 overflow-y-auto px-2.5 py-4 space-y-5">
        {NAV_SECTIONS.map((section) => {
          const visibleItems = section.items.filter(
            (item) => !item.requiredAny || hasPermission(permissions, item.requiredAny),
          );
          if (visibleItems.length === 0) return null;

          return (
            <div key={section.title} className="space-y-1">
              {!collapsed && (
                <p className="px-2.5 text-[10px] font-semibold tracking-wider text-slate-400">
                  {section.title}
                </p>
              )}
              <ul className="space-y-0.5">
                {visibleItems.map((item) => {
                  const active =
                    item.href === "/dashboard"
                      ? pathname === "/dashboard"
                      : pathname === item.href || pathname?.startsWith(`${item.href}/`);
                  const Icon = item.icon;
                  return (
                    <li key={item.href}>
                      <Link
                        href={item.href}
                        onClick={onCloseMobile}
                        title={collapsed ? item.label : undefined}
                        className={cn(
                          "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-xs font-medium transition-colors",
                          active
                            ? "bg-teal-600/25 text-teal-200 border border-teal-400/30"
                            : "text-slate-300 hover:bg-slate-800/80 hover:text-white",
                        )}
                      >
                        <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                        {!collapsed && <span className="truncate">{item.label}</span>}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </nav>

      {!collapsed && (
        <div className="border-t border-slate-700/70 px-3 py-2.5 text-[10px] text-slate-400">
          <p>Synthetic Demonstration Environment</p>
          <p>RBI Draft SOP (Configurable)</p>
        </div>
      )}
    </div>
  );

  return (
    <>
      <aside
        className={cn(
          "hidden lg:block shrink-0 border-r border-slate-800 transition-all duration-150",
          collapsed ? "w-16" : "w-60",
        )}
      >
        {navBody}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-slate-950/60" onClick={onCloseMobile} aria-hidden="true" />
          <aside className="relative z-10 w-64 max-w-[85vw] shadow-2xl">{navBody}</aside>
        </div>
      )}
    </>
  );
}
