"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { AppHeader } from "@/components/layout/AppHeader";
import { AppSidebar } from "@/components/layout/AppSidebar";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { useAuth } from "@/lib/auth/auth-context";

export default function ProtectedDashboardLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { me, loading } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    if (!loading && !me) {
      router.replace("/signin");
    }
  }, [loading, me, router]);

  if (loading || !me) {
    return (
      <div className="min-h-screen bg-[var(--bg-canvas)] p-6">
        <LoadingSkeleton rows={6} />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-[var(--bg-canvas)]">
      <AppSidebar
        permissions={me.permissions}
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((v) => !v)}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <AppHeader onOpenMobileMenu={() => setMobileOpen(true)} />
        <main id="main-content" className="mx-auto w-full max-w-[1600px] flex-1 p-4 sm:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}
