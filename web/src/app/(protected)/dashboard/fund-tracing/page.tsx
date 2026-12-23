"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowRight, GitBranch, Play, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { EmptyState } from "@/components/shared/EmptyState";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { TraceListOutSchema, type TraceListOut } from "@/types/api/contracts";

const CreateComplaintSchema = z.object({
  complaint_ref: z.string().min(3, "Complaint ref must be at least 3 characters").max(128),
  customer_ref: z.string().min(1, "Customer ref is required").max(128),
  txn_rrns_raw: z.string().min(3, "Provide at least one transaction RRN"),
  total_amount_paise: z.coerce.number().int().min(1, "Amount must be >= 1 paise"),
  strategy: z.enum(["HAIRCUT", "FIFO", "LIFO"]),
  narrative: z.string().max(8000).optional(),
});

const TRACE_STATUSES = ["ALL", "QUEUED", "RUNNING", "DONE", "FAILED"] as const;
type TraceStatusFilter = (typeof TRACE_STATUSES)[number];

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function FundTracingPage() {
  const router = useRouter();
  const reactId = useId();
  const { me, apiClient } = useAuth();
  const [traceLookup, setTraceLookup] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<TraceStatusFilter>("ALL");

  const canRead = hasPermission(me?.permissions, PERMISSIONS.TRACES_READ);

  // Traces requested by this tenant (`GET /v1/traces`, newest first, traces:read).
  const tracesQ = useQuery({
    queryKey: queryKeys.traces({ status: statusFilter, limit: 50 }),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<TraceListOut>("/v1/traces", {
        query: { limit: 50, ...(statusFilter === "ALL" ? {} : { status: statusFilter }) },
        schema: TraceListOutSchema,
      }),
  });
  const traces = tracesQ.data?.items ?? [];

  const form = useForm<z.input<typeof CreateComplaintSchema>, unknown, z.output<typeof CreateComplaintSchema>>({
    resolver: zodResolver(CreateComplaintSchema),
    defaultValues: {
      complaint_ref: `NCRP-SYN-${reactId.replace(/[^a-zA-Z0-9]/g, "").toUpperCase()}`,
      customer_ref: "CIF-PRBA-000001",
      txn_rrns_raw: "",
      total_amount_paise: 10000000,
      strategy: "HAIRCUT",
      narrative: "",
    },
  });

  const fileComplaintMut = useMutation({
    mutationFn: (values: z.infer<typeof CreateComplaintSchema>) => {
      const rrns = values.txn_rrns_raw
        .split(/[\s,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      return apiClient.post<{ complaint_id: string; trace_id: string; status: string }>("/v1/complaints", {
        complaint_ref: values.complaint_ref,
        customer_ref: values.customer_ref,
        reported_at: new Date().toISOString(),
        txn_rrns: rrns,
        total_amount_paise: values.total_amount_paise,
        strategy: values.strategy,
        narrative: values.narrative || null,
      });
    },
    onSuccess: (res) => {
      router.push(`/dashboard/fund-tracing/${res.trace_id}`);
    },
  });

  const handleOpenTrace = (e: React.FormEvent) => {
    e.preventDefault();
    const id = traceLookup.trim();
    if (!UUID_RE.test(id)) {
      setLookupError("Enter a valid Trace UUID.");
      return;
    }
    setLookupError(null);
    router.push(`/dashboard/fund-tracing/${id}`);
  };

  if (!canRead) {
    return (
      <PageHeader
        title="Fund Tracing"
        description="Access denied: traces:read permission is required."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Golden-Hour Fund Tracing"
        description="Initiate downstream taint-tracing across synthetic payment rails (HAIRCUT, FIFO, LIFO) or inspect an existing trace result."
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader>
            <div className="flex items-center gap-2 text-[var(--brand-teal)]">
              <GitBranch className="h-5 w-5" aria-hidden="true" />
              <CardTitle>Initiate Complaint & Downstream Trace</CardTitle>
            </div>
            <CardDescription>
              Submits <code className="font-mono">POST /v1/complaints</code> and queues a golden-hour taint trace. Requires{" "}
              <code className="font-mono">complaints:write</code>.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <PermissionGate
              grantedPermissions={me?.permissions}
              permission={PERMISSIONS.COMPLAINTS_WRITE}
              fallback={
                <p className="text-xs text-[var(--ink-muted)]">
                  Your role can inspect traces by ID but does not hold <code className="font-mono">complaints:write</code> to file new complaints.
                </p>
              }
            >
              <form onSubmit={form.handleSubmit((v) => fileComplaintMut.mutate(v))} className="space-y-3.5" noValidate>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="trace-complaint-ref">Complaint Reference</Label>
                    <Input id="trace-complaint-ref" {...form.register("complaint_ref")} />
                    {form.formState.errors.complaint_ref && (
                      <p className="text-xs text-red-700">{form.formState.errors.complaint_ref.message}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="trace-customer-ref">Customer Reference</Label>
                    <Input id="trace-customer-ref" {...form.register("customer_ref")} />
                    {form.formState.errors.customer_ref && (
                      <p className="text-xs text-red-700">{form.formState.errors.customer_ref.message}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="trace-amount">Reported Amount (Paise)</Label>
                    <Input id="trace-amount" type="number" {...form.register("total_amount_paise")} />
                    {form.formState.errors.total_amount_paise && (
                      <p className="text-xs text-red-700">{form.formState.errors.total_amount_paise.message}</p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="trace-strategy">Taint Allocation Strategy</Label>
                    <NativeSelect id="trace-strategy" {...form.register("strategy")}>
                      <option value="HAIRCUT">HAIRCUT (Pro-rata)</option>
                      <option value="FIFO">FIFO (First-In First-Out)</option>
                      <option value="LIFO">LIFO (Last-In First-Out)</option>
                    </NativeSelect>
                  </div>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="trace-rrns">Originating Transaction RRNs (comma or space separated)</Label>
                  <Input
                    id="trace-rrns"
                    placeholder="e.g. 612345000001, 612345000002"
                    {...form.register("txn_rrns_raw")}
                  />
                  {form.formState.errors.txn_rrns_raw && (
                    <p className="text-xs text-red-700">{form.formState.errors.txn_rrns_raw.message}</p>
                  )}
                </div>
                <div className="space-y-1">
                  <Label htmlFor="trace-narrative">Complaint Narrative (Optional)</Label>
                  <Textarea id="trace-narrative" rows={3} {...form.register("narrative")} />
                </div>
                {fileComplaintMut.error && <ErrorState error={fileComplaintMut.error} />}
                <Button type="submit" disabled={fileComplaintMut.isPending}>
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  {fileComplaintMut.isPending ? "Initiating Trace..." : "File Complaint & Start Trace"}
                </Button>
              </form>
            </PermissionGate>
          </CardContent>
        </Card>

        <Card className="lg:col-span-5 h-fit">
          <CardHeader>
            <CardTitle>Open Existing Trace</CardTitle>
            <CardDescription>
              Inspect downstream movement and recovery-priority recommendations via <code className="font-mono">GET /v1/traces/&#123;trace_id&#125;</code>.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleOpenTrace} className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="trace-uuid-input">Trace UUID</Label>
                <Input
                  id="trace-uuid-input"
                  value={traceLookup}
                  onChange={(e) => setTraceLookup(e.target.value)}
                  placeholder="01938a2e-..."
                  className="font-mono text-xs"
                />
                {lookupError && <p className="text-xs text-red-700">{lookupError}</p>}
              </div>
              <Button type="submit" variant="outline">
                <Search className="h-3.5 w-3.5" />
                Load Trace Workspace
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <div>
            <CardTitle>Recent Traces</CardTitle>
            <CardDescription>
              Latest 50 traces requested by your institution (<code className="font-mono">GET /v1/traces</code>).
            </CardDescription>
          </div>
          <div>
            <Label htmlFor="trace-status-filter" className="sr-only">
              Trace status
            </Label>
            <NativeSelect
              id="trace-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as TraceStatusFilter)}
              className="h-8 w-36 text-xs"
            >
              {TRACE_STATUSES.map((st) => (
                <option key={st} value={st}>
                  {st === "ALL" ? "All statuses" : st}
                </option>
              ))}
            </NativeSelect>
          </div>
        </CardHeader>
        <CardContent>
          {tracesQ.error ? <ErrorState error={tracesQ.error} onRetry={() => void tracesQ.refetch()} /> : null}
          {tracesQ.isLoading ? (
            <LoadingSkeleton rows={3} />
          ) : traces.length === 0 && !tracesQ.error ? (
            <EmptyState
              title="No traces yet"
              description="No traces match this filter. File a complaint above to start one."
            />
          ) : (
            <ul aria-label="Recent traces" className="space-y-2">
              {traces.map((t) => (
                <li key={t.id}>
                  <Link
                    href={`/dashboard/fund-tracing/${t.id}`}
                    className="flex items-center justify-between gap-3 rounded-md border border-[var(--border-subtle)] p-3 hover:bg-[var(--bg-subtle)]"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <StatusBadge domain="trace" status={t.status} />
                        <span className="font-mono text-xs font-semibold">{shortId(t.id)}</span>
                        <span className="text-[11px] text-[var(--ink-muted)]">{t.strategy}</span>
                        {t.truncated && (
                          <span className="text-[10px] font-medium text-amber-800 dark:text-amber-300">truncated</span>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] text-[var(--ink-muted)]">
                        Seed {formatPaiseToInr(t.total_seed_paise)} · Recoverable{" "}
                        {formatPaiseToInr(t.total_recoverable_paise)} · Started {formatIstDateTime(t.started_at, true)}
                      </p>
                    </div>
                    <ArrowRight className="h-4 w-4 shrink-0 text-[var(--ink-muted)]" aria-hidden="true" />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
