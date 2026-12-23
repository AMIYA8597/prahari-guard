"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { DataTable } from "@/components/shared/DataTable";
import { FilterBar, SearchInput } from "@/components/shared/FilterBar";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Label, NativeSelect } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { AlertListOutSchema, AlertOutSchema, type AlertListOut, type AlertOut } from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function AlertsPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [statusFilter, setStatusFilter] = useState<string>("");
  const [severityFilter, setSeverityFilter] = useState<string>("");
  const [kindFilter, setKindFilter] = useState<string>("");
  const [search, setSearch] = useState("");
  const [cursorStack, setCursorStack] = useState<string[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [dismissTarget, setDismissTarget] = useState<AlertOut | null>(null);
  const [dismissError, setDismissError] = useState<string | null>(null);

  const canRead = hasPermission(me?.permissions, PERMISSIONS.ALERTS_READ);

  const alertsQ = useQuery({
    queryKey: queryKeys.alerts({ status: statusFilter, cursor, limit: 50 }),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<AlertListOut>("/v1/alerts", {
        query: { status: statusFilter || undefined, limit: 50, cursor: cursor || undefined },
        schema: AlertListOutSchema,
      }),
  });

  const dismissMut = useMutation({
    mutationFn: async ({ alertId, reason }: { alertId: string; reason: string }) =>
      apiClient.post<AlertOut>(apiPath`/v1/alerts/${alertId}:dismiss`, { reason }, { schema: AlertOutSchema }),
    onSuccess: async () => {
      setDismissTarget(null);
      setDismissError(null);
      await queryClient.invalidateQueries({ queryKey: ["alerts"] });
    },
    onError: (err) => {
      setDismissError(formatApiErrorMessage(err));
    },
  });

  const filteredItems = useMemo(() => {
    const items = alertsQ.data?.items ?? [];
    const q = search.trim().toLowerCase();
    return items.filter((a) => {
      if (severityFilter && a.severity !== severityFilter) return false;
      if (kindFilter && a.kind !== kindFilter) return false;
      if (q) {
        const hay = `${a.id} ${a.dedupe_key} ${a.kind} ${a.subject_account_id ?? ""} ${a.decision_id ?? ""} ${a.reason_codes.join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [alertsQ.data, severityFilter, kindFilter, search]);

  const columns: ColumnDef<AlertOut, unknown>[] = [
    {
      accessorKey: "id",
      header: "Alert Ref",
      cell: ({ row }) => (
        <Link
          href={`/dashboard/alerts/${row.original.id}`}
          onClick={(e) => e.stopPropagation()}
          className="inline-flex min-h-6 items-center font-mono text-xs font-medium text-[var(--brand-cyan)] hover:underline"
        >
          {shortId(row.original.id)}
        </Link>
      ),
    },
    {
      accessorKey: "kind",
      header: "Risk Source",
      cell: ({ row }) => <span className="text-xs font-medium">{row.original.kind.replaceAll("_", " ")}</span>,
    },
    {
      accessorKey: "severity",
      header: "Risk Band",
      cell: ({ row }) => (
        <RiskBadge
          band={row.original.severity}
          score={row.original.score}
          showScore={row.original.score !== null && row.original.score !== undefined}
          status={row.original.score === null || row.original.score === undefined ? "UNAVAILABLE" : "AVAILABLE"}
        />
      ),
    },
    {
      accessorKey: "subject_account_id",
      header: "Account / Payment",
      cell: ({ row }) => (
        <div className="flex flex-col gap-1 text-[11px] font-mono">
          {row.original.subject_account_id ? (
            <Link
              href={`/dashboard/accounts/${row.original.subject_account_id}`}
              onClick={(e) => e.stopPropagation()}
              className="inline-flex min-h-6 items-center text-[var(--brand-cyan)] hover:underline"
            >
              Acct: {shortId(row.original.subject_account_id)}
            </Link>
          ) : null}
          {row.original.decision_id ? (
            <Link
              href={`/dashboard/payments/${row.original.decision_id}`}
              onClick={(e) => e.stopPropagation()}
              className="inline-flex min-h-6 items-center text-[var(--ink-secondary)] hover:underline"
            >
              Pay: {shortId(row.original.decision_id)}
            </Link>
          ) : null}
        </div>
      ),
    },
    {
      accessorKey: "reason_codes",
      header: "Reasons",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="text-xs text-[var(--ink-secondary)]">
          {row.original.reason_codes.slice(0, 3).join(", ") || "—"}
        </span>
      ),
    },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => <StatusBadge domain="alert" status={row.original.status} />,
    },
    {
      accessorKey: "created_at",
      header: "Created",
      cell: ({ row }) => (
        <span className="text-xs tabular-nums text-[var(--ink-muted)]">
          {formatIstDateTime(row.original.created_at, true)}
        </span>
      ),
    },
    {
      id: "actions",
      header: "Actions",
      enableSorting: false,
      cell: ({ row }) => (
        <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
          <Button variant="outline" size="sm" asChild>
            <Link href={`/dashboard/alerts/${row.original.id}`}>
              Review
              <ArrowRight className="h-3 w-3" />
            </Link>
          </Button>
          {row.original.status === "OPEN" && (
            <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.CASES_WRITE}>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setDismissError(null);
                  setDismissTarget(row.original);
                }}
              >
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                Dismiss
              </Button>
            </PermissionGate>
          )}
        </div>
      ),
    },
  ];

  if (!canRead) {
    return (
      <PageHeader
        title="Alerts"
        description="Access denied: your current role does not include alerts:read permission."
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Alert Operations Queue"
        description="Triage payer APP scam alerts, beneficiary mule alerts, consortium matches, and SOP breach signals."
      />

      <FilterBar
        hasActiveFilters={Boolean(statusFilter || severityFilter || kindFilter || search)}
        onReset={() => {
          setStatusFilter("");
          setSeverityFilter("");
          setKindFilter("");
          setSearch("");
          setCursor(null);
          setCursorStack([]);
        }}
      >
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="Search alert ID, account UUID, reason code..."
          label="Search alerts"
        />
        <div className="space-y-1">
          <Label htmlFor="alert-status-filter">Status</Label>
          <NativeSelect
            id="alert-status-filter"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setCursor(null);
              setCursorStack([]);
            }}
            className="w-36"
          >
            <option value="">All statuses</option>
            <option value="OPEN">Open</option>
            <option value="LINKED">Linked</option>
            <option value="DISMISSED">Dismissed</option>
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="alert-severity-filter">Risk Band</Label>
          <NativeSelect
            id="alert-severity-filter"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="w-36"
          >
            <option value="">All bands</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="alert-kind-filter">Risk Source</Label>
          <NativeSelect
            id="alert-kind-filter"
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value)}
            className="w-44"
          >
            <option value="">All sources</option>
            <option value="PAYER_APP_RISK">Payer APP Risk</option>
            <option value="PAYEE_MULE_RISK">Payee Mule Risk</option>
            <option value="CONSORTIUM_MATCH">Consortium Match</option>
            <option value="COMPLAINT_TRACE">Complaint Trace</option>
            <option value="SOP_BREACH">SOP Breach</option>
          </NativeSelect>
        </div>
      </FilterBar>

      <DataTable
        data={filteredItems}
        columns={columns}
        loading={alertsQ.isLoading}
        error={alertsQ.error}
        onRetry={() => void alertsQ.refetch()}
        caption="Operational risk alerts"
        emptyTitle="No alerts match these filters"
        emptyDescription="No alerts were returned for the selected status, risk band, or search criteria."
        onRowClick={(row) => router.push(`/dashboard/alerts/${row.id}`)}
        hasMore={Boolean(alertsQ.data?.has_more && alertsQ.data?.next_cursor)}
        hasPrevPage={cursorStack.length > 0}
        onNextPage={() => {
          if (alertsQ.data?.next_cursor) {
            setCursorStack((prev) => [...prev, cursor ?? ""]);
            setCursor(alertsQ.data.next_cursor);
          }
        }}
        onPrevPage={() => {
          const prev = [...cursorStack];
          const popped = prev.pop();
          setCursorStack(prev);
          setCursor(popped || null);
        }}
        renderMobileCard={(a) => (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <RiskBadge band={a.severity} score={a.score} showScore />
              <StatusBadge domain="alert" status={a.status} />
            </div>
            <p className="text-sm font-semibold">{a.kind.replaceAll("_", " ")}</p>
            <p className="text-xs font-mono text-[var(--ink-muted)]">{shortId(a.id)}</p>
            <p className="text-xs text-[var(--ink-secondary)]">{a.reason_codes.join(", ") || "—"}</p>
            <p className="text-[11px] tabular-nums text-[var(--ink-muted)]">{formatIstDateTime(a.created_at)}</p>
          </div>
        )}
      />

      <ConfirmationDialog
        open={Boolean(dismissTarget)}
        onOpenChange={(open) => {
          if (!open) setDismissTarget(null);
        }}
        title="Dismiss Risk Alert"
        description={`Confirm dismissal of alert ${dismissTarget ? shortId(dismissTarget.id) : ""}. This writes an immutable audit log entry.`}
        confirmLabel="Dismiss Alert"
        requireRemarks
        remarksMinLength={3}
        loading={dismissMut.isPending}
        errorMessage={dismissError}
        onConfirm={async (reason) => {
          if (!dismissTarget) return;
          await dismissMut.mutateAsync({ alertId: dismissTarget.id, reason });
        }}
      />
    </div>
  );
}
