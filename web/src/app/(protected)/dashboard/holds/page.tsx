"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRight, Clock, Lock, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { DataTable } from "@/components/shared/DataTable";
import { FilterBar, SearchInput } from "@/components/shared/FilterBar";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input, Label, NativeSelect, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { describeDeadline, formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { HoldListOutSchema, HoldOutSchema, type HoldListOut, type HoldOut } from "@/types/api/contracts";

const ProposeHoldSchema = z.object({
  account_id: z.string().uuid("Enter a valid Account UUID"),
  scope: z.enum(["AMOUNT", "ACCOUNT"]),
  amount_paise: z.coerce.number().int().optional(),
  basis: z.enum(["SUSPECTED_MULE_TRANSACTION", "SUSPECTED_MULE_ACCOUNT", "LEA_INSTRUCTION"]),
  reason_codes_raw: z.string().min(2, "Provide at least one reason code"),
  justification: z.string().max(4000).optional(),
  case_id: z.string().optional(),
});

function HoldsPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [stateFilter, setStateFilter] = useState("");
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const [cursorStack, setCursorStack] = useState<string[]>([]);
  const [proposeOpen, setProposeOpen] = useState(Boolean(searchParams.get("proposeAccount")));

  const canRead = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);

  const form = useForm<z.input<typeof ProposeHoldSchema>, unknown, z.output<typeof ProposeHoldSchema>>({
    resolver: zodResolver(ProposeHoldSchema),
    defaultValues: {
      account_id: searchParams.get("proposeAccount") ?? "",
      scope: "AMOUNT",
      amount_paise: 1000000,
      basis: "SUSPECTED_MULE_TRANSACTION",
      reason_codes_raw: "HIGH_PASS_THROUGH",
      justification: "",
      case_id: searchParams.get("caseId") ?? "",
    },
  });

  const holdsQ = useQuery({
    queryKey: queryKeys.holds({ state: stateFilter, cursor, limit: 50 }),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<HoldListOut>("/v1/holds", {
        query: { state: stateFilter || undefined, limit: 50, cursor: cursor || undefined },
        schema: HoldListOutSchema,
      }),
  });

  const proposeMut = useMutation({
    mutationFn: (v: z.infer<typeof ProposeHoldSchema>) =>
      apiClient.post<HoldOut>(
        "/v1/holds",
        {
          account_id: v.account_id.trim(),
          scope: v.scope,
          amount_paise: v.scope === "AMOUNT" && v.amount_paise ? v.amount_paise : null,
          basis: v.basis,
          linked_txn_refs: [],
          reason_codes: v.reason_codes_raw
            .split(/[\s,]+/)
            .map((s) => s.trim())
            .filter(Boolean),
          justification: v.justification?.trim() || null,
          case_id: v.case_id?.trim() ? v.case_id.trim() : null,
        },
        { schema: HoldOutSchema },
      ),
    onSuccess: async (created) => {
      setProposeOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["holds"] });
      router.push(`/dashboard/holds/${created.id}`);
    },
  });

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (holdsQ.data?.items ?? []).filter((h) => {
      if (!q) return true;
      return `${h.id} ${h.account_id} ${h.scope} ${h.basis} ${h.reason_codes.join(" ")}`.toLowerCase().includes(q);
    });
  }, [holdsQ.data, search]);

  const columns: ColumnDef<HoldOut, unknown>[] = [
    {
      accessorKey: "id",
      header: "Hold Ref",
      cell: ({ row }) => (
        <Link
          href={`/dashboard/holds/${row.original.id}`}
          onClick={(e) => e.stopPropagation()}
          className="font-mono text-xs font-semibold text-[var(--brand-cyan)] hover:underline"
        >
          {shortId(row.original.id)}
        </Link>
      ),
    },
    {
      accessorKey: "account_id",
      header: "Account",
      cell: ({ row }) => <span className="font-mono text-xs">{shortId(row.original.account_id)}</span>,
    },
    {
      accessorKey: "scope",
      header: "Scope / Amount",
      cell: ({ row }) => (
        <div className="text-xs">
          <span className="font-semibold">{row.original.scope}</span>
          <span className="block tabular-nums text-[var(--ink-muted)]">
            {row.original.effective_amount_paise
              ? formatPaiseToInr(row.original.effective_amount_paise)
              : row.original.scope === "ACCOUNT"
                ? "Account-level"
                : "—"}
          </span>
        </div>
      ),
    },
    {
      accessorKey: "state",
      header: "SOP State",
      cell: ({ row }) => <StatusBadge domain="hold" status={row.original.state} />,
    },
    {
      accessorKey: "next_deadline_at",
      header: "Next Deadline",
      cell: ({ row }) => {
        const dl = describeDeadline(row.original.next_deadline_at);
        return (
          <span
            className={`inline-flex items-center gap-1 text-xs tabular-nums ${
              dl.overdue ? "font-semibold text-red-700 dark:text-red-400" : "text-[var(--ink-muted)]"
            }`}
          >
            <Clock className="h-3 w-3" aria-hidden="true" />
            {row.original.next_deadline_at ? `${dl.label} (${row.original.next_deadline_kind ?? "SOP"})` : "—"}
          </span>
        );
      },
    },
    {
      accessorKey: "proposed_at",
      header: "Proposed",
      cell: ({ row }) => (
        <span className="text-xs tabular-nums text-[var(--ink-muted)]">
          {formatIstDateTime(row.original.proposed_at, true)}
        </span>
      ),
    },
    {
      id: "open",
      header: "",
      cell: ({ row }) => (
        <Button variant="outline" size="sm" asChild onClick={(e) => e.stopPropagation()}>
          <Link href={`/dashboard/holds/${row.original.id}`}>
            Review
            <ArrowRight className="h-3 w-3" />
          </Link>
        </Button>
      ),
    },
  ];

  if (!canRead) return <PageHeader title="Hold Management" description="Access denied: holds:read required." />;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Hold Management & Approval Workspace"
        description="Simulated RBI Draft SOP temporary debit-hold queue. Maker-checker approvals and statutory deadlines are enforced strictly by Part 1."
        actions={
          <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.HOLDS_PROPOSE}>
            <Button size="sm" onClick={() => setProposeOpen(true)}>
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Propose Synthetic Hold
            </Button>
          </PermissionGate>
        }
      />

      <div className="rounded-md border border-slate-300 bg-[var(--bg-subtle)] px-4 py-2.5 text-xs text-[var(--ink-secondary)]">
        <Lock className="mr-1.5 inline h-3.5 w-3.5 text-[var(--brand-navy)]" aria-hidden="true" />
        <strong>Simulation Notice:</strong> PRAHARI models temporary debit-hold workflows in a synthetic environment aligned to configurable draft SOP rules (<code className="font-mono">rbi_draft_2026_09_11.yaml</code>). It does not connect to or freeze live bank accounts.
      </div>

      <FilterBar
        hasActiveFilters={Boolean(stateFilter || search)}
        onReset={() => {
          setStateFilter("");
          setSearch("");
          setCursor(null);
          setCursorStack([]);
        }}
      >
        <SearchInput value={search} onChange={setSearch} placeholder="Search hold UUID, account UUID..." label="Search holds" />
        <div className="space-y-1">
          <Label htmlFor="hold-state-filter">SOP State</Label>
          <NativeSelect
            id="hold-state-filter"
            value={stateFilter}
            onChange={(e) => {
              setStateFilter(e.target.value);
              setCursor(null);
              setCursorStack([]);
            }}
            className="w-56"
          >
            <option value="">All states</option>
            <option value="PROPOSED">Proposed</option>
            <option value="PENDING_SECOND_APPROVAL">Pending 2nd Approval</option>
            <option value="ACTIVE_AWAITING_EXPLANATION">Active (Awaiting Explanation)</option>
            <option value="UNDER_REVIEW">Under Review</option>
            <option value="CONTINUED_REPORTED">Continued & Reported</option>
            <option value="LEA_DIRECTED">LEA Directed</option>
            <option value="RELEASED">Released</option>
            <option value="AUTO_RELEASED">Auto-Released</option>
            <option value="REJECTED_PROPOSAL">Rejected Proposal</option>
          </NativeSelect>
        </div>
      </FilterBar>

      <DataTable
        data={items}
        columns={columns}
        loading={holdsQ.isLoading}
        error={holdsQ.error}
        onRetry={() => void holdsQ.refetch()}
        caption="SOP Debit Holds"
        emptyTitle="No holds found"
        emptyDescription="No hold records matched your active state or search filters."
        onRowClick={(row) => router.push(`/dashboard/holds/${row.id}`)}
        hasMore={Boolean(holdsQ.data?.has_more && holdsQ.data?.next_cursor)}
        hasPrevPage={cursorStack.length > 0}
        onNextPage={() => {
          if (holdsQ.data?.next_cursor) {
            setCursorStack((prev) => [...prev, cursor ?? ""]);
            setCursor(holdsQ.data.next_cursor);
          }
        }}
        onPrevPage={() => {
          const prev = [...cursorStack];
          const popped = prev.pop();
          setCursorStack(prev);
          setCursor(popped || null);
        }}
        renderMobileCard={(h) => (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold">{shortId(h.id)}</span>
              <StatusBadge domain="hold" status={h.state} />
            </div>
            <p className="text-xs font-semibold">
              {h.scope} Hold {h.effective_amount_paise ? formatPaiseToInr(h.effective_amount_paise) : ""}
            </p>
            <p className="text-[11px] font-mono text-[var(--ink-muted)]">Acct: {shortId(h.account_id)}</p>
          </div>
        )}
      />

      <Dialog open={proposeOpen} onOpenChange={setProposeOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Propose Temporary Hold (Maker)</DialogTitle>
            <DialogDescription>
              Submits <code className="font-mono">POST /v1/holds</code>. Activation requires approval by a distinct Nodal/Compliance Officer.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={form.handleSubmit((v) => proposeMut.mutate(v))} className="mt-4 space-y-3" noValidate>
            <div className="space-y-1">
              <Label htmlFor="hold-acct-id">Account UUID</Label>
              <Input id="hold-acct-id" className="font-mono text-xs" {...form.register("account_id")} />
              {form.formState.errors.account_id && (
                <p className="text-xs text-red-700">{form.formState.errors.account_id.message}</p>
              )}
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor="hold-scope">Hold Scope</Label>
                <NativeSelect id="hold-scope" {...form.register("scope")}>
                  <option value="AMOUNT">AMOUNT</option>
                  <option value="ACCOUNT">ACCOUNT (requires 2nd approval)</option>
                </NativeSelect>
              </div>
              <div className="space-y-1">
                <Label htmlFor="hold-amount">Amount (Paise)</Label>
                <Input id="hold-amount" type="number" {...form.register("amount_paise")} />
              </div>
            </div>
            <div className="space-y-1">
              <Label htmlFor="hold-basis">Basis</Label>
              <NativeSelect id="hold-basis" {...form.register("basis")}>
                <option value="SUSPECTED_MULE_TRANSACTION">SUSPECTED_MULE_TRANSACTION</option>
                <option value="SUSPECTED_MULE_ACCOUNT">SUSPECTED_MULE_ACCOUNT</option>
                <option value="LEA_INSTRUCTION">LEA_INSTRUCTION</option>
              </NativeSelect>
            </div>
            <div className="space-y-1">
              <Label htmlFor="hold-reasons">Reason Codes (comma-separated)</Label>
              <Input id="hold-reasons" {...form.register("reason_codes_raw")} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="hold-just">Justification</Label>
              <Textarea id="hold-just" rows={3} {...form.register("justification")} />
            </div>
            {proposeMut.error && (
              <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
                {formatApiErrorMessage(proposeMut.error)}
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setProposeOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={proposeMut.isPending}>
                {proposeMut.isPending ? "Submitting..." : "Propose Hold"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default function HoldsPage() {
  return (
    <Suspense fallback={<div className="p-6 text-xs">Loading holds...</div>}>
      <HoldsPageInner />
    </Suspense>
  );
}
