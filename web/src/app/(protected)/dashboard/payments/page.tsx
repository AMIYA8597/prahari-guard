"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { AlertTriangle, ArrowRight, Play, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useMemo, useState } from "react";
import { DataTable } from "@/components/shared/DataTable";
import { FilterBar, SearchInput } from "@/components/shared/FilterBar";
import { PageHeader } from "@/components/shared/PageHeader";
import { FeatureFlagGate } from "@/components/shared/PermissionGate";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  PaymentDecisionListOutSchema,
  ScorePaymentResponseSchema,
  type PaymentDecisionDetailOut,
  type PaymentDecisionListOut,
  type ScorePaymentResponse,
} from "@/types/api/contracts";

export default function PaymentsPage() {
  const router = useRouter();
  const reactId = useId();
  const { me, apiClient } = useAuth();
  const [stateFilter, setStateFilter] = useState("");
  const [railFilter, setRailFilter] = useState("");
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const [cursorStack, setCursorStack] = useState<string[]>([]);

  // Simulator state
  const [simTxnRef, setSimTxnRef] = useState(
    `SIM-UPI-${reactId.replace(/[^a-zA-Z0-9]/g, "").toUpperCase()}`,
  );
  const [simPayerAcct, setSimPayerAcct] = useState("ACC-PRBA-000001");
  const [simPayerCif, setSimPayerCif] = useState("CIF-PRBA-000001");
  const [simPayeeVpa, setSimPayeeVpa] = useState("rahul.k@prbb");
  const [simAmountPaise, setSimAmountPaise] = useState("48000000");
  const [simOnCall, setSimOnCall] = useState(true);
  const [simScreenShare, setSimScreenShare] = useState(false);

  const canRead = hasPermission(me?.permissions, PERMISSIONS.PAYMENTS_READ);
  const canScore = hasPermission(me?.permissions, PERMISSIONS.PAYMENTS_SCORE);

  const paymentsQ = useQuery({
    queryKey: queryKeys.payments({ state: stateFilter, cursor, limit: 50 }),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<PaymentDecisionListOut>("/v1/payments", {
        query: { state: stateFilter || undefined, limit: 50, cursor: cursor || undefined },
        schema: PaymentDecisionListOutSchema,
      }),
  });

  const simScoreMut = useMutation({
    mutationFn: () =>
      apiClient.post<ScorePaymentResponse>(
        "/v1/payments/score",
        {
          txn_ref: simTxnRef,
          rail: "UPI",
          initiated_at: new Date().toISOString(),
          payer: { account_ref: simPayerAcct, customer_ref: simPayerCif },
          payee: { kind: "VPA", vpa: simPayeeVpa, verified_merchant: false },
          amount_paise: Number.parseInt(simAmountPaise, 10) || 100000,
          channel: "MOBILE_APP",
          session: {
            new_device: false,
            on_active_call: simOnCall,
            call_duration_seconds: simOnCall ? 1800 : 0,
            screen_share_active: simScreenShare,
            remote_access_app_present: false,
          },
        },
        { schema: ScorePaymentResponseSchema },
      ),
  });

  const items = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (paymentsQ.data?.items ?? []).filter((p) => {
      if (railFilter && p.rail !== railFilter) return false;
      if (q) {
        const hay = `${p.id} ${p.txn_ref} ${p.payer_account_id} ${p.action} ${p.reason_codes.join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [paymentsQ.data, railFilter, search]);

  const columns: ColumnDef<PaymentDecisionDetailOut, unknown>[] = [
    {
      accessorKey: "txn_ref",
      header: "Transaction Ref",
      cell: ({ row }) => (
        <Link
          href={`/dashboard/payments/${row.original.id}`}
          onClick={(e) => e.stopPropagation()}
          className="font-mono text-xs font-medium text-[var(--brand-cyan)] hover:underline"
        >
          {row.original.txn_ref}
        </Link>
      ),
    },
    {
      accessorKey: "amount_paise",
      header: "Amount",
      cell: ({ row }) => <span className="font-semibold tabular-nums">{formatPaiseToInr(row.original.amount_paise)}</span>,
    },
    {
      accessorKey: "rail",
      header: "Rail / Policy Action",
      cell: ({ row }) => (
        <div className="space-y-0.5 text-xs">
          <span className="font-mono font-medium">{row.original.rail}</span>
          <span className="block text-[11px] text-[var(--ink-muted)]">Action: {row.original.action}</span>
        </div>
      ),
    },
    {
      accessorKey: "payer_score",
      header: "Payer Risk",
      cell: ({ row }) => (
        <RiskBadge
          score={row.original.payer_score}
          status={row.original.degraded ? "FALLBACK_USED" : "AVAILABLE"}
          showScore
        />
      ),
    },
    {
      accessorKey: "payee_score",
      header: "Payee Risk",
      cell: ({ row }) => (
        <RiskBadge
          score={row.original.payee_score}
          status={row.original.payee_score === null || row.original.payee_score === undefined ? "UNAVAILABLE" : "AVAILABLE"}
          showScore
        />
      ),
    },
    {
      accessorKey: "state",
      header: "Payment State",
      cell: ({ row }) => <StatusBadge domain="payment" status={row.original.state} />,
    },
    {
      accessorKey: "created_at",
      header: "Timestamp",
      cell: ({ row }) => (
        <span className="text-xs tabular-nums text-[var(--ink-muted)]">
          {formatIstDateTime(row.original.created_at, true)}
        </span>
      ),
    },
    {
      id: "open",
      header: "",
      cell: ({ row }) => (
        <Button variant="outline" size="sm" asChild onClick={(e) => e.stopPropagation()}>
          <Link href={`/dashboard/payments/${row.original.id}`}>
            Inspect
            <ArrowRight className="h-3 w-3" />
          </Link>
        </Button>
      ),
    },
  ];

  if (!canRead) {
    return (
      <PageHeader
        title="Payments"
        description="Access denied: your current role does not include payments:read permission."
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Payment Decisions & Payer Protection"
        description="Review real-time APP scam scoring, policy obligations (delay, trusted-person confirmation, hold for review), and payment settlement states."
      />

      <Tabs defaultValue="decisions">
        <TabsList>
          <TabsTrigger value="decisions">Payment Decisions</TabsTrigger>
          <FeatureFlagGate flag="DEV_DEMO_SIMULATOR">
            <TabsTrigger value="simulator">APP Warning Simulator (Synthetic Demo)</TabsTrigger>
          </FeatureFlagGate>
        </TabsList>

        <TabsContent value="decisions" className="space-y-4">
          <FilterBar
            hasActiveFilters={Boolean(stateFilter || railFilter || search)}
            onReset={() => {
              setStateFilter("");
              setRailFilter("");
              setSearch("");
              setCursor(null);
              setCursorStack([]);
            }}
          >
            <SearchInput
              value={search}
              onChange={setSearch}
              placeholder="Search txn_ref, decision UUID, action..."
              label="Search payments"
            />
            <div className="space-y-1">
              <Label htmlFor="pay-state-filter">Payment State</Label>
              <NativeSelect
                id="pay-state-filter"
                value={stateFilter}
                onChange={(e) => {
                  setStateFilter(e.target.value);
                  setCursor(null);
                  setCursorStack([]);
                }}
                className="w-48"
              >
                <option value="">All states</option>
                <option value="UNDER_REVIEW">Under Review</option>
                <option value="DELAYED">Delayed</option>
                <option value="AWAITING_TRUSTED_CONFIRMATION">Awaiting Trusted Confirm</option>
                <option value="APPROVED">Approved</option>
                <option value="EXECUTED">Executed</option>
                <option value="DECLINED">Declined</option>
                <option value="CANCELLED">Cancelled</option>
              </NativeSelect>
            </div>
            <div className="space-y-1">
              <Label htmlFor="pay-rail-filter">Rail</Label>
              <NativeSelect
                id="pay-rail-filter"
                value={railFilter}
                onChange={(e) => setRailFilter(e.target.value)}
                className="w-32"
              >
                <option value="">All rails</option>
                <option value="UPI">UPI</option>
                <option value="IMPS">IMPS</option>
                <option value="NEFT">NEFT</option>
                <option value="RTGS">RTGS</option>
              </NativeSelect>
            </div>
          </FilterBar>

          <DataTable
            data={items}
            columns={columns}
            loading={paymentsQ.isLoading}
            error={paymentsQ.error}
            onRetry={() => void paymentsQ.refetch()}
            caption="Payment decisions"
            emptyTitle="No payment decisions found"
            emptyDescription="No scored payment decisions matched your active filters."
            onRowClick={(row) => router.push(`/dashboard/payments/${row.id}`)}
            hasMore={Boolean(paymentsQ.data?.has_more && paymentsQ.data?.next_cursor)}
            hasPrevPage={cursorStack.length > 0}
            onNextPage={() => {
              if (paymentsQ.data?.next_cursor) {
                setCursorStack((prev) => [...prev, cursor ?? ""]);
                setCursor(paymentsQ.data.next_cursor);
              }
            }}
            onPrevPage={() => {
              const prev = [...cursorStack];
              const popped = prev.pop();
              setCursorStack(prev);
              setCursor(popped || null);
            }}
            renderMobileCard={(p) => (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold">{p.txn_ref}</span>
                  <StatusBadge domain="payment" status={p.state} />
                </div>
                <p className="text-sm font-bold tabular-nums">{formatPaiseToInr(p.amount_paise)}</p>
                <div className="flex flex-wrap gap-2">
                  <RiskBadge score={p.payer_score} showScore />
                  <span className="text-xs text-[var(--ink-muted)]">Policy: {p.action}</span>
                </div>
                <p className="text-[11px] text-[var(--ink-muted)]">{shortId(p.id)}</p>
              </div>
            )}
          />
        </TabsContent>

        <TabsContent value="simulator">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-6">
              <CardHeader>
                <CardTitle>Synthetic Payer Protection Replay</CardTitle>
                <CardDescription>
                  Calls <code className="font-mono">POST /v1/payments/score</code> when permitted by backend RBAC (
                  <code className="font-mono">payments:score</code>). Demonstrates how a bank app renders an APP scam warning without accusing the beneficiary.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3.5">
                {!canScore && (
                  <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
                    Your current role does not hold machine scope <code className="font-mono">payments:score</code>. Submitting will return a real backend <code className="font-mono">403 Forbidden</code> unless authenticated with a scoring-enabled principal.
                  </div>
                )}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="sim-txn-ref">Synthetic Txn Ref</Label>
                    <Input id="sim-txn-ref" value={simTxnRef} onChange={(e) => setSimTxnRef(e.target.value)} />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="sim-amount">Amount (Paise)</Label>
                    <Input
                      id="sim-amount"
                      type="number"
                      value={simAmountPaise}
                      onChange={(e) => setSimAmountPaise(e.target.value)}
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="sim-payer-acct">Payer Account Ref</Label>
                    <Input id="sim-payer-acct" value={simPayerAcct} onChange={(e) => setSimPayerAcct(e.target.value)} />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="sim-payer-cif">Payer Customer Ref</Label>
                    <Input id="sim-payer-cif" value={simPayerCif} onChange={(e) => setSimPayerCif(e.target.value)} />
                  </div>
                </div>
                <div className="space-y-1">
                  <Label htmlFor="sim-payee-vpa">Synthetic Beneficiary VPA</Label>
                  <Input id="sim-payee-vpa" value={simPayeeVpa} onChange={(e) => setSimPayeeVpa(e.target.value)} />
                </div>
                <div className="flex flex-wrap gap-4 pt-1 text-xs">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={simOnCall}
                      onChange={(e) => setSimOnCall(e.target.checked)}
                    />
                    On Active Call (30 min)
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={simScreenShare}
                      onChange={(e) => setSimScreenShare(e.target.checked)}
                    />
                    Screen Share Active
                  </label>
                </div>
                <Button onClick={() => simScoreMut.mutate()} disabled={simScoreMut.isPending}>
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  {simScoreMut.isPending ? "Scoring via Backend..." : "Execute Synthetic Score Request"}
                </Button>
                {simScoreMut.error && (
                  <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-xs text-red-900">
                    {formatApiErrorMessage(simScoreMut.error)}
                  </div>
                )}
              </CardContent>
            </Card>

            <Card className="lg:col-span-6">
              <CardHeader>
                <CardTitle>Simulated Bank App Warning Preview</CardTitle>
                <CardDescription>
                  Reflects the actual response returned by the backend scoring pipeline.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {!simScoreMut.data ? (
                  <p className="text-xs text-[var(--ink-muted)]">
                    Submit a synthetic payment request to view the real model assessment, policy action, and customer warning message.
                  </p>
                ) : (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <StatusBadge domain="payment" status={simScoreMut.data.state} />
                      <span className="text-xs font-mono">
                        Policy {simScoreMut.data.policy_version} · {simScoreMut.data.server_latency_ms.toFixed(1)} ms
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      <RiskBadge
                        band={simScoreMut.data.payer_risk.band}
                        score={simScoreMut.data.payer_risk.score}
                        showScore
                      />
                      <RiskBadge
                        band={simScoreMut.data.payee_risk.band}
                        score={simScoreMut.data.payee_risk.score}
                        showScore
                      />
                    </div>
                    <div className="rounded-lg border-2 border-amber-400 bg-amber-50 p-4 text-amber-950 dark:border-amber-700 dark:bg-amber-950/50 dark:text-amber-100">
                      <div className="flex items-start gap-2.5">
                        <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-700 dark:text-amber-300" />
                        <div className="space-y-1.5">
                          <p className="text-sm font-semibold">
                            Simulated Customer Pause Notice ({simScoreMut.data.action})
                          </p>
                          <p className="text-xs leading-relaxed">
                            {simScoreMut.data.customer_message?.text ??
                              "Unusual payment pattern detected (such as an active call or new beneficiary). Take a moment to verify who asked you to make this payment before proceeding. No accusation is made against the recipient."}
                          </p>
                          <p className="text-[11px] font-mono opacity-80">
                            Obligations: {simScoreMut.data.obligations.join(", ") || "NONE"}
                          </p>
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 text-xs">
                      <AlertTriangle className="h-3.5 w-3.5 text-[var(--ink-muted)]" />
                      <span>Reasons: {simScoreMut.data.reasons.join(", ")}</span>
                    </div>
                    <Button variant="outline" size="sm" asChild>
                      <Link href={`/dashboard/payments/${simScoreMut.data.decision_id}`}>
                        Inspect Persisted Decision Record
                      </Link>
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}
