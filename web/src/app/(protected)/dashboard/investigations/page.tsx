"use client";

import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRight, Clock } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { DataTable } from "@/components/shared/DataTable";
import { FilterBar, SearchInput } from "@/components/shared/FilterBar";
import { PageHeader } from "@/components/shared/PageHeader";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Label, NativeSelect } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { describeDeadline, formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { CaseListOutSchema, type CaseListOut, type CaseOut } from "@/types/api/contracts";

export default function InvestigationsPage() {
  const router = useRouter();
  const { me, apiClient } = useAuth();
  const [statusFilter, setStatusFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const [cursorStack, setCursorStack] = useState<string[]>([]);

  const canRead = hasPermission(me?.permissions, PERMISSIONS.CASES_READ);

  const casesQ = useQuery({
    queryKey: queryKeys.cases({ status: statusFilter, cursor, limit: 50 }),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<CaseListOut>("/v1/cases", {
        query: { status: statusFilter || undefined, limit: 50, cursor: cursor || undefined },
        schema: CaseListOutSchema,
      }),
  });

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (casesQ.data?.items ?? []).filter((c) => {
      if (priorityFilter && String(c.priority) !== priorityFilter) return false;
      if (q) {
        const hay = `${c.id} ${c.case_number} ${c.kind} ${c.subject_account_id ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [casesQ.data, priorityFilter, search]);

  const columns: ColumnDef<CaseOut, unknown>[] = [
    {
      accessorKey: "case_number",
      header: "Case Ref",
      cell: ({ row }) => (
        <Link
          href={`/dashboard/investigations/${row.original.id}`}
          onClick={(e) => e.stopPropagation()}
          className="font-mono text-xs font-semibold text-[var(--brand-cyan)] hover:underline"
        >
          {row.original.case_number}
        </Link>
      ),
    },
    {
      accessorKey: "kind",
      header: "Kind",
      cell: ({ row }) => <span className="text-xs font-medium">{row.original.kind.replaceAll("_", " ")}</span>,
    },
    {
      accessorKey: "priority",
      header: "Priority",
      cell: ({ row }) => <span className="font-mono text-xs font-semibold">P{row.original.priority}</span>,
    },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => <StatusBadge domain="case" status={row.original.status} />,
    },
    {
      accessorKey: "subject_account_id",
      header: "Primary Account",
      cell: ({ row }) =>
        row.original.subject_account_id ? (
          <Link
            href={`/dashboard/accounts/${row.original.subject_account_id}`}
            onClick={(e) => e.stopPropagation()}
            className="font-mono text-xs text-[var(--brand-cyan)] hover:underline"
          >
            {shortId(row.original.subject_account_id)}
          </Link>
        ) : (
          <span className="text-xs text-[var(--ink-muted)]">—</span>
        ),
    },
    {
      accessorKey: "sla_due_at",
      header: "SLA Deadline",
      cell: ({ row }) => {
        const dl = describeDeadline(row.original.sla_due_at);
        return (
          <span
            className={`inline-flex items-center gap-1 text-xs tabular-nums ${
              dl.overdue ? "font-semibold text-red-700 dark:text-red-400" : "text-[var(--ink-muted)]"
            }`}
          >
            <Clock className="h-3 w-3" aria-hidden="true" />
            {dl.label}
          </span>
        );
      },
    },
    {
      id: "open",
      header: "",
      cell: ({ row }) => (
        <Button variant="outline" size="sm" asChild onClick={(e) => e.stopPropagation()}>
          <Link href={`/dashboard/investigations/${row.original.id}`}>
            Open Workspace
            <ArrowRight className="h-3 w-3" />
          </Link>
        </Button>
      ),
    },
  ];

  if (!canRead) {
    return (
      <PageHeader
        title="Investigations"
        description="Access denied: cases:read permission is required."
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Investigation & Case Management"
        description="Manage fraud cases, examine linked alerts and evidence bundles, record immutable investigation notes, and collaborate with the grounded AI Investigator."
      />

      <FilterBar
        hasActiveFilters={Boolean(statusFilter || priorityFilter || search)}
        onReset={() => {
          setStatusFilter("");
          setPriorityFilter("");
          setSearch("");
          setCursor(null);
          setCursorStack([]);
        }}
      >
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="Search case number, UUID, account UUID..."
          label="Search cases"
        />
        <div className="space-y-1">
          <Label htmlFor="case-status-filter">Case Status</Label>
          <NativeSelect
            id="case-status-filter"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setCursor(null);
              setCursorStack([]);
            }}
            className="w-48"
          >
            <option value="">All statuses</option>
            <option value="NEW">New</option>
            <option value="IN_REVIEW">In Review</option>
            <option value="ACTION_PENDING_APPROVAL">Action Pending Approval</option>
            <option value="ACTIONED">Actioned</option>
            <option value="CLOSED_CONFIRMED">Closed (Confirmed)</option>
            <option value="CLOSED_FALSE_POSITIVE">Closed (False Positive)</option>
            <option value="CLOSED_NO_ACTION">Closed (No Action)</option>
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="case-priority-filter">Priority</Label>
          <NativeSelect
            id="case-priority-filter"
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            className="w-32"
          >
            <option value="">All</option>
            <option value="1">P1</option>
            <option value="2">P2</option>
            <option value="3">P3</option>
            <option value="4">P4</option>
            <option value="5">P5</option>
          </NativeSelect>
        </div>
      </FilterBar>

      <DataTable
        data={items}
        columns={columns}
        loading={casesQ.isLoading}
        error={casesQ.error}
        onRetry={() => void casesQ.refetch()}
        caption="Investigation cases"
        emptyTitle="No active investigations"
        emptyDescription="No cases matched your active filters in this institution."
        onRowClick={(row) => router.push(`/dashboard/investigations/${row.id}`)}
        hasMore={Boolean(casesQ.data?.has_more && casesQ.data?.next_cursor)}
        hasPrevPage={cursorStack.length > 0}
        onNextPage={() => {
          if (casesQ.data?.next_cursor) {
            setCursorStack((prev) => [...prev, cursor ?? ""]);
            setCursor(casesQ.data.next_cursor);
          }
        }}
        onPrevPage={() => {
          const prev = [...cursorStack];
          const popped = prev.pop();
          setCursorStack(prev);
          setCursor(popped || null);
        }}
        renderMobileCard={(c) => (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold">{c.case_number}</span>
              <StatusBadge domain="case" status={c.status} />
            </div>
            <p className="text-xs font-medium">{c.kind.replaceAll("_", " ")} · Priority P{c.priority}</p>
            <p className="text-[11px] tabular-nums text-[var(--ink-muted)]">
              Opened {formatIstDateTime(c.opened_at, true)}
            </p>
          </div>
        )}
      />
    </div>
  );
}
