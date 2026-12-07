"use client";

import { useQuery } from "@tanstack/react-query";
import { Bell, CheckCheck } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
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

export interface DerivedNotification {
  id: string;
  kind: "ALERT" | "HOLD" | "SOP_BREACH";
  title: string;
  subtitle: string;
  timestamp: string;
  href: string;
}

export function NotificationBell() {
  const { me, apiClient } = useAuth();
  const [open, setOpen] = useState(false);
  const [readIds, setReadIds] = useState<Set<string>>(() => new Set());

  const canAlerts = hasPermission(me?.permissions, PERMISSIONS.ALERTS_READ);
  const canHolds = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);
  const canBreaches = hasPermission(me?.permissions, PERMISSIONS.REPORTS_READ);

  const alertsQuery = useQuery({
    queryKey: ["notif-alerts", me?.tenant_code],
    enabled: Boolean(me && canAlerts),
    queryFn: () =>
      apiClient.get<AlertListOut>("/v1/alerts", {
        query: { status: "OPEN", limit: 5 },
        schema: AlertListOutSchema,
      }),
    staleTime: 30_000,
  });

  const holdsQuery = useQuery({
    queryKey: ["notif-holds", me?.tenant_code],
    enabled: Boolean(me && canHolds),
    queryFn: () =>
      apiClient.get<HoldListOut>("/v1/holds", {
        query: { state: "PROPOSED", limit: 5 },
        schema: HoldListOutSchema,
      }),
    staleTime: 30_000,
  });

  const breachesQuery = useQuery({
    queryKey: ["notif-breaches", me?.tenant_code],
    enabled: Boolean(me && canBreaches),
    queryFn: () =>
      apiClient.get<SopBreachListOut>("/v1/reports/sop-breaches", {
        query: { limit: 5 },
        schema: SopBreachListOutSchema,
      }),
    staleTime: 30_000,
  });

  const items = useMemo<DerivedNotification[]>(() => {
    const list: DerivedNotification[] = [];
    for (const a of alertsQuery.data?.items ?? []) {
      list.push({
        id: `alert:${a.id}`,
        kind: "ALERT",
        title: `${a.severity} Alert — ${a.kind.replaceAll("_", " ")}`,
        subtitle: a.reason_codes.slice(0, 2).join(", ") || a.dedupe_key,
        timestamp: a.created_at,
        href: `/dashboard/alerts/${a.id}`,
      });
    }
    for (const h of holdsQuery.data?.items ?? []) {
      list.push({
        id: `hold:${h.id}`,
        kind: "HOLD",
        title: `Hold Proposal Pending Approval`,
        subtitle: `${h.scope} hold (${h.basis.replaceAll("_", " ")})`,
        timestamp: h.proposed_at,
        href: `/dashboard/holds/${h.id}`,
      });
    }
    for (const b of breachesQuery.data?.items ?? []) {
      if (!b.resolved_at) {
        list.push({
          id: `breach:${b.id}`,
          kind: "SOP_BREACH",
          title: `SOP Deadline Breach — ${b.kind.replaceAll("_", " ")}`,
          subtitle: `Lag ${b.lag_seconds}s`,
          timestamp: b.detected_at,
          href: b.hold_id ? `/dashboard/holds/${b.hold_id}` : "/dashboard/reports",
        });
      }
    }
    return list.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime()).slice(0, 8);
  }, [alertsQuery.data, holdsQuery.data, breachesQuery.data]);

  const unreadCount = items.filter((i) => !readIds.has(i.id)).length;

  return (
    <div className="relative">
      <div className="relative inline-flex">
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Notifications (${unreadCount} unread)`}
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className="relative"
        >
          <Bell className="h-4 w-4" aria-hidden="true" />
        </Button>
        {unreadCount > 0 && (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white tabular-nums"
          >
            {unreadCount}
          </span>
        )}
      </div>

      {open && (
        <div
          role="region"
          aria-label="Notification centre"
          className="absolute right-0 z-50 mt-2 w-80 max-w-[90vw] rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] shadow-xl"
        >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-2.5">
            <span className="text-xs font-semibold">Operational Queue Feed</span>
            <button
              type="button"
              onClick={() => setReadIds(new Set(items.map((i) => i.id)))}
              className="inline-flex items-center gap-1 text-[11px] text-[var(--brand-cyan)] hover:underline cursor-pointer"
            >
              <CheckCheck className="h-3 w-3" aria-hidden="true" />
              Mark all read
            </button>
          </div>
          <div className="max-h-80 divide-y divide-[var(--border-subtle)] overflow-y-auto">
            {items.length === 0 ? (
              <p className="p-4 text-xs text-[var(--ink-muted)]">No open operational alerts or pending holds.</p>
            ) : (
              items.map((item) => {
                const isRead = readIds.has(item.id);
                return (
                  <Link
                    key={item.id}
                    href={item.href}
                    onClick={() => {
                      setReadIds((prev) => new Set(prev).add(item.id));
                      setOpen(false);
                    }}
                    className={`block px-4 py-2.5 hover:bg-[var(--bg-subtle)] ${isRead ? "opacity-65" : ""}`}
                  >
                    <p className="text-xs font-medium text-[var(--ink-primary)]">{item.title}</p>
                    <p className="mt-0.5 text-[11px] text-[var(--ink-muted)] truncate">{item.subtitle}</p>
                    <p className="mt-1 text-[10px] tabular-nums text-[var(--ink-muted)]">
                      {formatIstDateTime(item.timestamp, true)}
                    </p>
                  </Link>
                );
              })
            )}
          </div>
          <div className="border-t border-[var(--border-subtle)] px-4 py-2 text-center">
            <Link
              href="/dashboard/notifications"
              onClick={() => setOpen(false)}
              className="text-xs font-medium text-[var(--brand-cyan)] hover:underline"
            >
              View all notifications
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
