"use client";

import { LogOut, Menu, Moon, Search, Settings, Sun, User } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { NotificationBell } from "./NotificationBell";
import { GlobalSearchModal } from "./GlobalSearchModal";
import { TenantSwitcher } from "./TenantSwitcher";

export function AppHeader({ onOpenMobileMenu }: { onOpenMobileMenu: () => void }) {
  const pathname = usePathname();
  const { me, signOut } = useAuth();
  const [searchOpen, setSearchOpen] = useState(false);
  const [dark, setDark] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
  };

  const segments = (pathname ?? "/dashboard").split("/").filter(Boolean);

  return (
    <>
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-[var(--border-default)] bg-[var(--bg-surface)] px-4 sm:px-6">
        <div className="flex items-center gap-3 min-w-0">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden shrink-0"
            onClick={onOpenMobileMenu}
            aria-label="Open navigation menu"
          >
            <Menu className="h-5 w-5" />
          </Button>

          <nav aria-label="Breadcrumb" className="hidden sm:flex items-center gap-1.5 text-xs text-[var(--ink-muted)] truncate">
            {segments.map((seg, idx) => {
              const href = `/${segments.slice(0, idx + 1).join("/")}`;
              const isLast = idx === segments.length - 1;
              return (
                <span key={href} className="flex items-center gap-1.5 truncate">
                  {idx > 0 && <span>/</span>}
                  {isLast ? (
                    <span className="font-medium text-[var(--ink-primary)] capitalize truncate">
                      {seg.replaceAll("-", " ")}
                    </span>
                  ) : (
                    <Link href={href} className="hover:text-[var(--ink-primary)] capitalize">
                      {seg.replaceAll("-", " ")}
                    </Link>
                  )}
                </span>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setSearchOpen(true)}
            className="gap-2 text-xs text-[var(--ink-muted)]"
          >
            <Search className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden md:inline">Search...</span>
            <kbd className="hidden lg:inline rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-1 text-[10px] text-[var(--ink-secondary)]">
              Ctrl K
            </kbd>
          </Button>

          <TenantSwitcher />

          <NotificationBell />

          <Button
            variant="ghost"
            size="icon"
            onClick={toggleTheme}
            aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
          >
            {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </Button>

          <div className="relative">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setMenuOpen((v) => !v)}
              aria-expanded={menuOpen}
              className="gap-2"
            >
              <User className="h-4 w-4" aria-hidden="true" />
              <span className="hidden md:inline max-w-[140px] truncate text-xs font-medium">
                {me?.display_name ?? "Operator"}
              </span>
            </Button>
            {menuOpen && (
              <div className="absolute right-0 z-50 mt-2 w-64 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 shadow-xl">
                <p className="text-xs font-semibold text-[var(--ink-primary)]">{me?.display_name}</p>
                <p className="mt-0.5 text-[11px] font-mono text-[var(--ink-muted)] truncate">
                  {me?.principal_id}
                </p>
                <div className="mt-2 flex flex-wrap gap-1">
                  {me?.roles.map((r) => (
                    <span
                      key={r}
                      className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] font-medium"
                    >
                      {r}
                    </span>
                  ))}
                </div>
                <div className="mt-3 space-y-1 border-t border-[var(--border-subtle)] pt-2">
                  <Link
                    href="/dashboard/settings"
                    onClick={() => setMenuOpen(false)}
                    className="flex items-center gap-2 rounded px-2 py-1.5 text-xs hover:bg-[var(--bg-subtle)]"
                  >
                    <Settings className="h-3.5 w-3.5" aria-hidden="true" />
                    Preferences & Security
                  </Link>
                  <button
                    type="button"
                    onClick={() => void signOut()}
                    className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-xs text-red-700 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/40 cursor-pointer"
                  >
                    <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                    Sign Out
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      <GlobalSearchModal open={searchOpen} onOpenChange={setSearchOpen} />
    </>
  );
}
