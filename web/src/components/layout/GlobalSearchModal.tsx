"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Label, NativeSelect } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import {
  AlertListOutSchema,
  CaseListOutSchema,
  HoldListOutSchema,
  PaymentDecisionListOutSchema,
  type AlertListOut,
  type CaseListOut,
  type HoldListOut,
  type PaymentDecisionListOut,
} from "@/types/api/contracts";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function GlobalSearchModal({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const router = useRouter();
  const { me, apiClient } = useAuth();
  const [query, setQuery] = useState("");
  const [jumpTarget, setJumpTarget] = useState("cases");

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        onOpenChange(!open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onOpenChange]);

  const canAlerts = hasPermission(me?.permissions, PERMISSIONS.ALERTS_READ);
  const canCases = hasPermission(me?.permissions, PERMISSIONS.CASES_READ);
  const canPayments = hasPermission(me?.permissions, PERMISSIONS.PAYMENTS_READ);
  const canHolds = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);

  const alertsQ = useQuery({
    queryKey: ["gsearch-alerts", me?.tenant_code],
    enabled: open && canAlerts,
    queryFn: () => apiClient.get<AlertListOut>("/v1/alerts", { query: { limit: 25 }, schema: AlertListOutSchema }),
  });
  const casesQ = useQuery({
    queryKey: ["gsearch-cases", me?.tenant_code],
    enabled: open && canCases,
    queryFn: () => apiClient.get<CaseListOut>("/v1/cases", { query: { limit: 25 }, schema: CaseListOutSchema }),
  });
  const paymentsQ = useQuery({
    queryKey: ["gsearch-payments", me?.tenant_code],
    enabled: open && canPayments,
    queryFn: () =>
      apiClient.get<PaymentDecisionListOut>("/v1/payments", {
        query: { limit: 25 },
        schema: PaymentDecisionListOutSchema,
      }),
  });
  const holdsQ = useQuery({
    queryKey: ["gsearch-holds", me?.tenant_code],
    enabled: open && canHolds,
    queryFn: () => apiClient.get<HoldListOut>("/v1/holds", { query: { limit: 25 }, schema: HoldListOutSchema }),
  });

  const qLower = query.trim().toLowerCase();
  const isUuid = UUID_RE.test(query.trim());

  const results = useMemo(() => {
    if (!qLower) return [];
    const hits: Array<{ category: string; label: string; sub: string; href: string }> = [];

    for (const a of alertsQ.data?.items ?? []) {
      if (
        a.id.toLowerCase().includes(qLower) ||
        a.dedupe_key.toLowerCase().includes(qLower) ||
        a.kind.toLowerCase().includes(qLower) ||
        (a.subject_account_id && a.subject_account_id.toLowerCase().includes(qLower))
      ) {
        hits.push({
          category: "Alert",
          label: `${a.severity} ${a.kind}`,
          sub: a.id,
          href: `/dashboard/alerts/${a.id}`,
        });
      }
    }
    for (const c of casesQ.data?.items ?? []) {
      if (
        c.id.toLowerCase().includes(qLower) ||
        c.case_number.toLowerCase().includes(qLower) ||
        c.kind.toLowerCase().includes(qLower)
      ) {
        hits.push({
          category: "Case",
          label: `${c.case_number} (${c.status})`,
          sub: c.id,
          href: `/dashboard/investigations/${c.id}`,
        });
      }
    }
    for (const p of paymentsQ.data?.items ?? []) {
      if (p.id.toLowerCase().includes(qLower) || p.txn_ref.toLowerCase().includes(qLower)) {
        hits.push({
          category: "Payment",
          label: `${p.txn_ref} — ${p.action}`,
          sub: p.id,
          href: `/dashboard/payments/${p.id}`,
        });
      }
    }
    for (const h of holdsQ.data?.items ?? []) {
      if (h.id.toLowerCase().includes(qLower) || h.account_id.toLowerCase().includes(qLower)) {
        hits.push({
          category: "Hold",
          label: `${h.scope} Hold (${h.state})`,
          sub: h.id,
          href: `/dashboard/holds/${h.id}`,
        });
      }
    }
    return hits.slice(0, 12);
  }, [qLower, alertsQ.data, casesQ.data, paymentsQ.data, holdsQ.data]);

  const navigateDirectUuid = () => {
    const id = query.trim();
    if (!UUID_RE.test(id)) return;
    const map: Record<string, string> = {
      cases: `/dashboard/investigations/${id}`,
      accounts: `/dashboard/accounts/${id}`,
      graph: `/dashboard/graph/${id}`,
      payments: `/dashboard/payments/${id}`,
      holds: `/dashboard/holds/${id}`,
      traces: `/dashboard/fund-tracing/${id}`,
      alerts: `/dashboard/alerts/${id}`,
    };
    onOpenChange(false);
    router.push(map[jumpTarget] ?? `/dashboard/investigations/${id}`);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Global Scoped Search</DialogTitle>
          <DialogDescription>
            Search permitted references within your active institution (<span className="font-mono">{me?.tenant_code}</span>).
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-4">
          <div className="relative">
            <Label htmlFor="global-search-input" className="sr-only">
              Search by reference or UUID
            </Label>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-muted)]" />
            <Input
              id="global-search-input"
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search case number, txn_ref, alert dedupe key, or paste UUID..."
              className="pl-9"
            />
          </div>

          {isUuid && (
            <div className="flex flex-wrap items-center gap-2 rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3">
              <span className="text-xs font-medium">Direct UUID Jump:</span>
              <NativeSelect
                aria-label="Target resource type"
                value={jumpTarget}
                onChange={(e) => setJumpTarget(e.target.value)}
                className="h-8 w-40 text-xs"
              >
                <option value="cases">Investigation Case</option>
                <option value="accounts">Account Profile</option>
                <option value="graph">Graph Explorer</option>
                <option value="payments">Payment Decision</option>
                <option value="holds">SOP Hold</option>
                <option value="traces">Fund Trace</option>
                <option value="alerts">Alert</option>
              </NativeSelect>
              <Button size="sm" onClick={navigateDirectUuid}>
                Open
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          )}

          <div className="max-h-72 space-y-1 overflow-y-auto">
            {qLower.length === 0 ? (
              <p className="text-xs text-[var(--ink-muted)]">
                Type a reference (e.g., <code className="font-mono">PRBA-UPI</code>,{" "}
                <code className="font-mono">CASE-</code>) or paste any resource UUID.
              </p>
            ) : results.length === 0 ? (
              <p className="text-xs text-[var(--ink-muted)]">
                No matching records found in recent pages. Paste an exact UUID above to open directly.
              </p>
            ) : (
              results.map((r) => (
                <button
                  key={`${r.category}-${r.sub}`}
                  type="button"
                  onClick={() => {
                    onOpenChange(false);
                    router.push(r.href);
                  }}
                  className="flex w-full items-center justify-between rounded-md border border-transparent px-3 py-2 text-left hover:border-[var(--border-default)] hover:bg-[var(--bg-subtle)] cursor-pointer"
                >
                  <div>
                    <span className="text-xs font-semibold text-[var(--ink-primary)]">{r.label}</span>
                    <p className="text-[11px] font-mono text-[var(--ink-muted)]">{r.sub}</p>
                  </div>
                  <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--ink-secondary)]">
                    {r.category}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
