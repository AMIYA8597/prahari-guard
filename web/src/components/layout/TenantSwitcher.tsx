"use client";

import { useQuery } from "@tanstack/react-query";
import { Building2 } from "lucide-react";
import { useState } from "react";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { queryKeys } from "@/lib/query/query-keys";
import { TenantMembershipOutSchema, type TenantMembershipOut } from "@/types/api/contracts";

const TenantMembershipListSchema = z.array(TenantMembershipOutSchema);

/**
 * Institution switcher. Lists the caller's active memberships from `GET /v1/me/tenants`; the
 * server still re-checks membership on every request after a switch. Manual code entry stays
 * available as a fallback when the list cannot be loaded.
 */
export function TenantSwitcher() {
  const { me, tenantCode, switchTenant, apiClient } = useAuth();
  const [open, setOpen] = useState(false);
  const [manualCode, setManualCode] = useState("");
  const [switchErr, setSwitchErr] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);

  const tenantsQ = useQuery({
    queryKey: queryKeys.myTenants(),
    enabled: open,
    staleTime: 60_000,
    queryFn: () =>
      apiClient.get<TenantMembershipOut[]>("/v1/me/tenants", { schema: TenantMembershipListSchema }),
  });

  const activeCode = tenantCode ?? me?.tenant_code ?? null;

  const doSwitch = async (code: string) => {
    setSwitchErr(null);
    setPending(code);
    try {
      await switchTenant(code);
      setOpen(false);
      setManualCode("");
    } catch (err) {
      setSwitchErr(err instanceof Error ? err.message : "Switch failed");
    } finally {
      setPending(null);
    }
  };

  const others = (tenantsQ.data ?? []).filter((t) => t.tenant_code !== activeCode);

  return (
    <div className="relative">
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen((v) => !v)}
        title="Switch institution context"
        aria-expanded={open}
        className="gap-1.5 text-xs font-mono"
      >
        <Building2 className="h-3.5 w-3.5 text-[var(--brand-teal)]" aria-hidden="true" />
        <span className="sr-only">Switch institution </span>
        <span>{activeCode ?? "—"}</span>
      </Button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-72 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 shadow-xl">
          <p className="text-xs font-semibold">Active Institution</p>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            Current: <span className="font-mono">{me?.tenant_code}</span> ({me?.tenant_kind})
          </p>

          {tenantsQ.isLoading && <p className="mt-2 text-[11px] text-[var(--ink-muted)]">Loading institutions…</p>}

          {tenantsQ.data && (
            <ul aria-label="Your institutions" className="mt-2.5 space-y-1">
              {others.length === 0 ? (
                <li className="text-[11px] text-[var(--ink-muted)]">No other institutions on your account.</li>
              ) : (
                others.map((t) => (
                  <li key={t.tenant_id}>
                    <button
                      type="button"
                      disabled={pending !== null}
                      onClick={() => void doSwitch(t.tenant_code)}
                      className="flex w-full items-center justify-between gap-2 rounded border border-[var(--border-subtle)] px-2 py-1.5 text-left text-xs hover:bg-[var(--bg-subtle)] disabled:opacity-60 cursor-pointer"
                    >
                      <span className="font-mono font-semibold">{t.tenant_code}</span>
                      <span className="truncate text-[10px] text-[var(--ink-muted)]">
                        {t.tenant_kind} · {t.roles.join(", ")}
                      </span>
                    </button>
                  </li>
                ))
              )}
            </ul>
          )}

          {tenantsQ.isError && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void doSwitch(manualCode);
              }}
              className="mt-2.5 space-y-2"
            >
              <p className="text-[11px] text-[var(--ink-muted)]">
                Could not load your institutions. Enter a tenant code instead.
              </p>
              <Input
                value={manualCode}
                onChange={(e) => setManualCode(e.target.value)}
                placeholder="Enter tenant code (e.g. PRBB)"
                aria-label="Institution tenant code"
                className="h-8 text-xs font-mono uppercase"
              />
              <div className="flex justify-end">
                <Button type="submit" size="sm" disabled={!manualCode.trim() || pending !== null}>
                  Switch
                </Button>
              </div>
            </form>
          )}

          {switchErr && <p className="mt-2 text-[11px] text-red-700">{switchErr}</p>}
          <div className="mt-2 flex justify-end">
            <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
              Close
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
