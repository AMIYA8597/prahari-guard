"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Bell, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { EmptyState } from "@/components/shared/EmptyState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import {
  AlertListOutSchema,
  HoldListOutSchema,
  SopBreachListOutSchema,
  type AlertListOut,
  type HoldListOut,
  type SopBreachListOut,
} from "@/types/api/contracts";

export default function NotificationsPage() {
  const { me, apiClient } = useAuth();
  const [readIds, setReadIds] = useState<Set<string>>(() => new Set());

  const canAlerts = hasPermission(me?.permissions, PERMISSIONS.ALERTS_READ);
  const canHolds = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);
  const canBreaches = hasPermission(me?.permissions, PERMISSIONS.REPORTS_READ);

  const alertsQ = useQuery({
    queryKey: ["notif-page-alerts", me?.tenant_code],
    enabled: canAlerts,
    queryFn: () =>
      apiClient.get<AlertListOut>("/v1/alerts", { query: { status: "OPEN", limit: 25 }, schema: AlertListOutSchema }),
  });

  const holdsQ = useQuery({
    queryKey: ["notif-page-holds", me?.tenant_code],
    enabled: canHolds,
    queryFn: () =>
      apiClient.get<HoldListOut>("/v1/holds", { query: { state: "PROPOSED", limit: 25 }, schema: HoldListOutSchema }),
  });

  const breachesQ = useQuery({
    queryKey: ["notif-page-breaches", me?.tenant_code],
    enabled: canBreaches,
    queryFn: () =>
      apiClient.get<SopBreachListOut>("/v1/reports/sop-breaches", {
        query: { limit: 25 },
        schema: SopBreachListOutSchema,
      }),
  });

  const items = useMemo(() => {
    const out: Array<{ id: string; category: string; title: string; detail: string; at: string; href: string }> = [];
    for (const a of alertsQ.data?.items ?? []) {
      out.push({
        id: `alert:${a.id}`,
        category: "Alert",
        title: `${a.severity} Alert (${a.kind})`,
        detail: a.reason_codes.join(", ") || a.dedupe_key,
        at: a.created_at,
        href: `/dashboard/alerts/${a.id}`,
      });
    }
    for (const h of holdsQ.data?.items ?? []) {
      out.push({
        id: `hold:${h.id}`,
        category: "Hold Approval",
        title: `${h.scope} Hold Proposed`,
        detail: h.reason_codes.join(", "),
        at: h.proposed_at,
        href: `/dashboard/holds/${h.id}`,
      });
    }
    for (const b of breachesQ.data?.items ?? []) {
      if (!b.resolved_at) {
        out.push({
          id: `breach:${b.id}`,
          category: "SOP Breach",
          title: b.kind.replaceAll("_", " "),
          detail: `Lag ${b.lag_seconds}s`,
          at: b.detected_at,
          href: b.hold_id ? `/dashboard/holds/${b.hold_id}` : "/dashboard/reports",
        });
      }
    }
    return out.sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
  }, [alertsQ.data, holdsQ.data, breachesQ.data]);

  const loading = alertsQ.isLoading || holdsQ.isLoading || breachesQ.isLoading;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Notifications & Activity Centre"
        description="Live operational notifications derived from permitted alerts, pending hold approvals, and SOP breach events."
        actions={
          <Button variant="outline" size="sm" onClick={() => setReadIds(new Set(items.map((i) => i.id)))}>
            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            Mark All Read
          </Button>
        }
      />

      {loading ? (
        <LoadingSkeleton rows={5} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No active notifications"
          description="All open alerts, pending hold proposals, and SOP deadlines in your scope are clear."
        />
      ) : (
        <div className="space-y-2.5">
          {items.map((item) => {
            const read = readIds.has(item.id);
            return (
              <Card key={item.id} className={read ? "opacity-65" : ""}>
                <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-start gap-3">
                    {item.category === "SOP Breach" ? (
                      <AlertTriangle className="mt-0.5 h-4 w-4 text-red-600 shrink-0" />
                    ) : (
                      <Bell className="mt-0.5 h-4 w-4 text-[var(--brand-cyan)] shrink-0" />
                    )}
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-[var(--bg-subtle)] px-2 py-0.5 text-[10px] font-semibold uppercase">
                          {item.category}
                        </span>
                        <span className="text-sm font-semibold">{item.title}</span>
                      </div>
                      <p className="mt-1 text-xs text-[var(--ink-secondary)]">{item.detail}</p>
                      <p className="mt-1 text-[11px] tabular-nums text-[var(--ink-muted)]">
                        {formatIstDateTime(item.at)}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {!read && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setReadIds((prev) => new Set(prev).add(item.id))}
                      >
                        Mark read
                      </Button>
                    )}
                    <Button variant="outline" size="sm" asChild>
                      <Link href={item.href}>Inspect</Link>
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
