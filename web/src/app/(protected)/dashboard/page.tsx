"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Clock,
  FolderSearch,
  Lock,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { ChartDatum } from "@/components/charts/DashboardCharts";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { getFeatureFlags } from "@/lib/constants/features";
import { describeDeadline, formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { formatKpiCount } from "@/lib/utils/kpi";
import { usePrefersReducedMotion } from "@/lib/utils/reduced-motion";
import {
  AlertListOutSchema,
  CaseListOutSchema,
  DashboardSummaryOutSchema,
  HealthReadySchema,
  HoldListOutSchema,
  PaymentDecisionListOutSchema,
  SopBreachListOutSchema,
  SopMisOutSchema,
  type AlertListOut,
  type CaseListOut,
  type DashboardSummaryOut,
  type HealthReady,
  type HoldListOut,
  type PaymentDecisionListOut,
  type SopBreachListOut,
  type SopMisOut,
} from "@/types/api/contracts";

const DistributionBarChart = dynamic(
  () => import("@/components/charts/DashboardCharts").then((m) => m.DistributionBarChart),
  { ssr: false, loading: () => <div className="h-64 animate-pulse rounded-lg bg-[var(--bg-subtle)]" /> },
);

const DistributionPieChart = dynamic(
  () => import("@/components/charts/DashboardCharts").then((m) => m.DistributionPieChart),
  { ssr: false, loading: () => <div className="h-64 animate-pulse rounded-lg bg-[var(--bg-subtle)]" /> },
);

const NetworkFlowScene = dynamic(() => import("@/components/3d/NetworkFlowScene"), {
  ssr: false,
  loading: () => <div className="h-64 animate-pulse rounded-lg bg-slate-900" />,
});

export default function DashboardPage() {
  const { me, apiClient } = useAuth();
  const flags = getFeatureFlags();
  const reducedMotion = usePrefersReducedMotion();
  const [show3D, setShow3D] = useState(false);
  const [alertWindowFilter, setAlertWindowFilter] = useState<"ALL" | "24H" | "7D">("ALL");

  const perms = me?.permissions ?? [];
  const canAlerts = hasPermission(perms, PERMISSIONS.ALERTS_READ);
  const canPayments = hasPermission(perms, PERMISSIONS.PAYMENTS_READ);
  const canCases = hasPermission(perms, PERMISSIONS.CASES_READ);
  const canHolds = hasPermission(perms, PERMISSIONS.HOLDS_READ);
  const canReports = hasPermission(perms, PERMISSIONS.REPORTS_READ);

  const healthQ = useQuery({
    queryKey: queryKeys.health(),
    queryFn: () => apiClient.get<HealthReady>("/health/ready", { schema: HealthReadySchema }),
    staleTime: 60_000,
  });

  // Exact tenant-scoped counts; the server only fills sections the caller may read.
  const summaryQ = useQuery({
    queryKey: queryKeys.dashboardSummary(),
    queryFn: () =>
      apiClient.get<DashboardSummaryOut>("/v1/dashboard/summary", { schema: DashboardSummaryOutSchema }),
    staleTime: 30_000,
  });
  const summary = summaryQ.data;

  const alertsQ = useQuery({
    queryKey: queryKeys.alerts({ scope: "dashboard", limit: 50 }),
    enabled: canAlerts,
    queryFn: () =>
      apiClient.get<AlertListOut>("/v1/alerts", { query: { limit: 50 }, schema: AlertListOutSchema }),
  });

  const paymentsQ = useQuery({
    queryKey: queryKeys.payments({ scope: "dashboard", limit: 50 }),
    enabled: canPayments,
    queryFn: () =>
      apiClient.get<PaymentDecisionListOut>("/v1/payments", {
        query: { limit: 50 },
        schema: PaymentDecisionListOutSchema,
      }),
  });

  const casesQ = useQuery({
    queryKey: queryKeys.cases({ scope: "dashboard", limit: 50 }),
    enabled: canCases,
    queryFn: () =>
      apiClient.get<CaseListOut>("/v1/cases", { query: { limit: 50 }, schema: CaseListOutSchema }),
  });

  const holdsQ = useQuery({
    queryKey: queryKeys.holds({ scope: "dashboard", limit: 50 }),
    enabled: canHolds,
    queryFn: () =>
      apiClient.get<HoldListOut>("/v1/holds", { query: { limit: 50 }, schema: HoldListOutSchema }),
  });

  const misQ = useQuery({
    queryKey: queryKeys.sopMis(),
    enabled: canReports,
    queryFn: () => apiClient.get<SopMisOut>("/v1/reports/sop-mis", { schema: SopMisOutSchema }),
  });

  const breachesQ = useQuery({
    queryKey: queryKeys.sopBreaches({ scope: "dashboard", limit: 20 }),
    enabled: canReports,
    queryFn: () =>
      apiClient.get<SopBreachListOut>("/v1/reports/sop-breaches", {
        query: { limit: 20 },
        schema: SopBreachListOutSchema,
      }),
  });

  const filteredAlerts = useMemo(() => {
    const items = alertsQ.data?.items ?? [];
    if (alertWindowFilter === "ALL") return items;
    const refNow = alertsQ.dataUpdatedAt || 0;
    if (!refNow) return items;
    const cutoffMs = alertWindowFilter === "24H" ? 86_400_000 : 7 * 86_400_000;
    return items.filter((a) => refNow - new Date(a.created_at).getTime() <= cutoffMs);
  }, [alertsQ.data, alertsQ.dataUpdatedAt, alertWindowFilter]);

  const openAlerts = useMemo(
    () => filteredAlerts.filter((a) => a.status === "OPEN"),
    [filteredAlerts],
  );
  const criticalAlerts = useMemo(
    () => openAlerts.filter((a) => a.severity === "CRITICAL" || a.severity === "HIGH").slice(0, 5),
    [openAlerts],
  );

  const payments = useMemo(() => paymentsQ.data?.items ?? [], [paymentsQ.data]);
  const highRiskPayments = useMemo(
    () => payments.filter((p) => p.payer_score >= 0.65 || (p.payee_score ?? 0) >= 0.65),
    [payments],
  );
  const degradedPayments = useMemo(() => payments.filter((p) => p.degraded), [payments]);

  const cases = useMemo(() => casesQ.data?.items ?? [], [casesQ.data]);
  const activeCases = useMemo(
    () => cases.filter((c) => !c.status.startsWith("CLOSED_")),
    [cases],
  );

  const holds = useMemo(() => holdsQ.data?.items ?? [], [holdsQ.data]);
  const pendingHolds = useMemo(
    () => holds.filter((h) => h.state === "PROPOSED" || h.state === "PENDING_SECOND_APPROVAL"),
    [holds],
  );

  const severityChartData: ChartDatum[] = useMemo(() => {
    const counts = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0 };
    for (const a of filteredAlerts) {
      if (a.severity in counts) counts[a.severity as keyof typeof counts] += 1;
    }
    return [
      { name: "Critical", value: counts.CRITICAL, color: "#dc2626" },
      { name: "High", value: counts.HIGH, color: "#ea580c" },
      { name: "Medium", value: counts.MEDIUM, color: "#d97706" },
      { name: "Low", value: counts.LOW, color: "#16a34a" },
    ];
  }, [filteredAlerts]);

  const workloadChartData: ChartDatum[] = useMemo(() => {
    const map = { NEW: 0, IN_REVIEW: 0, ACTION_PENDING_APPROVAL: 0, CLOSED: 0 };
    for (const c of cases) {
      if (c.status === "NEW") map.NEW += 1;
      else if (c.status === "IN_REVIEW" || c.status === "ACTIONED") map.IN_REVIEW += 1;
      else if (c.status === "ACTION_PENDING_APPROVAL") map.ACTION_PENDING_APPROVAL += 1;
      else if (c.status.startsWith("CLOSED_")) map.CLOSED += 1;
    }
    return [
      { name: "New", value: map.NEW, color: "#d97706" },
      { name: "In Review", value: map.IN_REVIEW, color: "#0284c7" },
      { name: "Pending Approval", value: map.ACTION_PENDING_APPROVAL, color: "#ea580c" },
      { name: "Closed", value: map.CLOSED, color: "#16a34a" },
    ];
  }, [cases]);

  const isLoading =
    (canAlerts && alertsQ.isLoading) ||
    (canPayments && paymentsQ.isLoading) ||
    (canCases && casesQ.isLoading) ||
    (canHolds && holdsQ.isLoading);

  // A failed summary is not fatal: the cards fall back to page counts marked with "+".
  const firstError = alertsQ.error ?? paymentsQ.error ?? casesQ.error ?? holdsQ.error;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Operational Command Centre"
        description={`Real-time fraud intelligence workspace for ${me?.tenant_code} (${me?.tenant_kind}). Metrics reflect bounded server queries within your authorised tenant scope.`}
        badges={
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
              healthQ.data?.status === "ready" || healthQ.data?.status === "ok"
                ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200"
                : "border-slate-300 bg-slate-100 text-slate-700"
            }`}
          >
            <Activity className="h-3 w-3" aria-hidden="true" />
            Backend: {healthQ.data?.status ?? (healthQ.isLoading ? "Checking..." : "Check")}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="dash-window" className="sr-only">
              Alert time window
            </label>
            <NativeSelect
              id="dash-window"
              value={alertWindowFilter}
              onChange={(e) => setAlertWindowFilter(e.target.value as "ALL" | "24H" | "7D")}
              className="h-8 w-36 text-xs"
            >
              <option value="ALL">All fetched alerts</option>
              <option value="24H">Last 24 hours</option>
              <option value="7D">Last 7 days</option>
            </NativeSelect>
            {flags.SCENE_3D_NETWORK && !reducedMotion && (
              <Button
                variant="outline"
                size="sm"
                className="hidden lg:inline-flex"
                onClick={() => setShow3D((v) => !v)}
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                {show3D ? "Hide 3D Scene" : "Load 3D Network"}
              </Button>
            )}
          </div>
        }
      />

      {firstError ? <ErrorState error={firstError} /> : null}
      {isLoading ? <LoadingSkeleton rows={4} /> : null}

      {!isLoading && (
        <>
          <section aria-label="Operational summary metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {canAlerts && (
              <Card>
                <CardContent className="p-4">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-[var(--ink-muted)]">Open Alerts</span>
                    <ShieldAlert className="h-4 w-4 text-orange-600" aria-hidden="true" />
                  </div>
                  <p className="mt-2 text-2xl font-bold tabular-nums" data-testid="kpi-open-alerts">
                    {formatKpiCount(summary?.open_alerts, openAlerts.length, alertsQ.data?.has_more)}
                  </p>
                  <p className="mt-1 text-xs text-[var(--ink-muted)]">
                    {criticalAlerts.length} high/critical in the latest {alertsQ.data?.items.length ?? 0}
                  </p>
                </CardContent>
              </Card>
            )}

            {canPayments && (
              <Card>
                <CardContent className="p-4">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-[var(--ink-muted)]">Payments Under Review</span>
                    <Activity className="h-4 w-4 text-[var(--brand-cyan)]" aria-hidden="true" />
                  </div>
                  <p className="mt-2 text-2xl font-bold tabular-nums" data-testid="kpi-review-payments">
                    {formatKpiCount(
                      summary?.review_decisions,
                      payments.filter((p) => p.state === "UNDER_REVIEW").length,
                      paymentsQ.data?.has_more,
                    )}
                  </p>
                  <p className="mt-1 text-xs text-[var(--ink-muted)]">
                    {highRiskPayments.length} high-risk, {degradedPayments.length} degraded in the latest{" "}
                    {payments.length}
                  </p>
                </CardContent>
              </Card>
            )}

            {canCases && (
              <Card>
                <CardContent className="p-4">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-[var(--ink-muted)]">Active Investigations</span>
                    <FolderSearch className="h-4 w-4 text-[var(--brand-teal)]" aria-hidden="true" />
                  </div>
                  <p className="mt-2 text-2xl font-bold tabular-nums" data-testid="kpi-open-cases">
                    {formatKpiCount(summary?.open_cases, activeCases.length, casesQ.data?.has_more)}
                  </p>
                  <p className="mt-1 text-xs text-[var(--ink-muted)]">
                    {summary
                      ? `${summary.quarantined_evidence} evidence files in quarantine`
                      : `Total cases in page: ${cases.length}`}
                  </p>
                </CardContent>
              </Card>
            )}

            {canHolds && (
              <Card>
                <CardContent className="p-4">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-[var(--ink-muted)]">
                      {misQ.data ? "Active Held Amount (MIS)" : "Pending Hold Approvals"}
                    </span>
                    <Lock className="h-4 w-4 text-red-600" aria-hidden="true" />
                  </div>
                  <p className="mt-2 text-2xl font-bold tabular-nums">
                    {misQ.data
                      ? formatPaiseToInr(misQ.data.active_amount_held_paise, true)
                      : formatKpiCount(summary?.proposed_holds, pendingHolds.length, holdsQ.data?.has_more)}
                  </p>
                  <p className="mt-1 text-xs text-[var(--ink-muted)]">
                    {misQ.data
                      ? `${misQ.data.proposed_count + misQ.data.pending_second_approval_count} pending, ${misQ.data.open_breaches_count} open breaches`
                      : summary
                        ? `${summary.approved_holds} approved holds active`
                        : `${holds.length} holds in current page`}
                  </p>
                </CardContent>
              </Card>
            )}
          </section>

          {show3D && flags.SCENE_3D_NETWORK && !reducedMotion && (
            <div className="hidden lg:block">
              <NetworkFlowScene
                tenantCode={me?.tenant_code ?? "TENANT"}
                alertCount={openAlerts.length}
                holdCount={pendingHolds.length}
                paymentCount={payments.length}
              />
            </div>
          )}

          {(canAlerts || canCases) && (
            <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {canAlerts && (
                <DistributionBarChart
                  title="Alert Severity Distribution"
                  description="Computed from bounded /v1/alerts query results."
                  data={severityChartData}
                />
              )}
              {canCases && (
                <DistributionPieChart
                  title="Investigation Workload"
                  description="Case lifecycle distribution across current page."
                  data={workloadChartData}
                />
              )}
            </section>
          )}

          <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between">
                <div>
                  <CardTitle>Priority Operational Queue</CardTitle>
                  <CardDescription>Critical alerts, degraded assessments, and pending hold approvals.</CardDescription>
                </div>
                {canAlerts && (
                  <Link href="/dashboard/alerts" className="text-xs font-medium text-[var(--brand-cyan)] hover:underline">
                    All alerts
                  </Link>
                )}
              </CardHeader>
              <CardContent className="space-y-2.5">
                {criticalAlerts.length === 0 && pendingHolds.length === 0 && degradedPayments.length === 0 ? (
                  <p className="text-xs text-[var(--ink-muted)]">No urgent operational items in your current scope.</p>
                ) : (
                  <>
                    {criticalAlerts.map((a) => (
                      <Link
                        key={a.id}
                        href={`/dashboard/alerts/${a.id}`}
                        className="flex items-center justify-between gap-3 rounded-md border border-[var(--border-subtle)] p-3 hover:bg-[var(--bg-subtle)]"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <RiskBadge band={a.severity} score={a.score} />
                            <span className="text-xs font-semibold truncate">{a.kind.replaceAll("_", " ")}</span>
                          </div>
                          <p className="mt-1 text-[11px] font-mono text-[var(--ink-muted)] truncate">
                            {shortId(a.id)} · {a.reason_codes.slice(0, 2).join(", ") || "Triggered"}
                          </p>
                        </div>
                        <ArrowRight className="h-4 w-4 shrink-0 text-[var(--ink-muted)]" />
                      </Link>
                    ))}
                    {pendingHolds.slice(0, 4).map((h) => (
                      <Link
                        key={h.id}
                        href={`/dashboard/holds/${h.id}`}
                        className="flex items-center justify-between gap-3 rounded-md border border-[var(--border-subtle)] p-3 hover:bg-[var(--bg-subtle)]"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <StatusBadge domain="hold" status={h.state} />
                            <span className="text-xs font-semibold">
                              {h.scope} Hold {h.amount_paise ? formatPaiseToInr(h.amount_paise) : ""}
                            </span>
                          </div>
                          <p className="mt-1 text-[11px] font-mono text-[var(--ink-muted)]">
                            Hold {shortId(h.id)} · {formatIstDateTime(h.proposed_at, true)}
                          </p>
                        </div>
                        <ArrowRight className="h-4 w-4 shrink-0 text-[var(--ink-muted)]" />
                      </Link>
                    ))}
                    {degradedPayments.slice(0, 3).map((p) => (
                      <Link
                        key={p.id}
                        href={`/dashboard/payments/${p.id}`}
                        className="flex items-center justify-between gap-3 rounded-md border border-amber-300 bg-amber-50/40 p-3 hover:bg-amber-50 dark:border-amber-800 dark:bg-amber-950/30"
                      >
                        <div className="min-w-0">
                          <p className="text-xs font-semibold text-amber-900 dark:text-amber-200">
                            Degraded Assessment — {p.txn_ref}
                          </p>
                          <p className="mt-0.5 text-[11px] text-amber-800 dark:text-amber-300">
                            {formatPaiseToInr(p.amount_paise)} · Fallback scoring recorded
                          </p>
                        </div>
                        <ArrowRight className="h-4 w-4 shrink-0" />
                      </Link>
                    ))}
                  </>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex flex-row items-center justify-between">
                <div>
                  <CardTitle>Deadlines & SOP Compliance</CardTitle>
                  <CardDescription>Upcoming case SLAs, hold expiry windows, and recorded SOP breaches.</CardDescription>
                </div>
                {canHolds && (
                  <Link href="/dashboard/holds" className="text-xs font-medium text-[var(--brand-cyan)] hover:underline">
                    Manage holds
                  </Link>
                )}
              </CardHeader>
              <CardContent className="space-y-2.5">
                {activeCases.slice(0, 4).map((c) => {
                  const dl = describeDeadline(c.sla_due_at);
                  return (
                    <Link
                      key={c.id}
                      href={`/dashboard/investigations/${c.id}`}
                      className="flex items-center justify-between gap-3 rounded-md border border-[var(--border-subtle)] p-3 hover:bg-[var(--bg-subtle)]"
                    >
                      <div className="min-w-0">
                        <p className="text-xs font-semibold">
                          {c.case_number} · {c.kind.replaceAll("_", " ")}
                        </p>
                        <p className="mt-0.5 flex items-center gap-1 text-[11px] text-[var(--ink-muted)]">
                          <Clock className="h-3 w-3" aria-hidden="true" />
                          <span className={dl.overdue ? "font-semibold text-red-700 dark:text-red-400" : ""}>
                            {dl.label}
                          </span>
                        </p>
                      </div>
                      <StatusBadge domain="case" status={c.status} />
                    </Link>
                  );
                })}
                {(breachesQ.data?.items ?? []).slice(0, 3).map((b) => (
                  <div
                    key={b.id}
                    className="flex items-center justify-between gap-3 rounded-md border border-red-300 bg-red-50/50 p-3 dark:border-red-900 dark:bg-red-950/30"
                  >
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="h-4 w-4 text-red-600 shrink-0" aria-hidden="true" />
                      <div>
                        <p className="text-xs font-semibold text-red-900 dark:text-red-200">
                          SOP Breach: {b.kind.replaceAll("_", " ")}
                        </p>
                        <p className="text-[11px] text-red-800 dark:text-red-300">
                          Lag {b.lag_seconds}s · Due {formatIstDateTime(b.due_at, true)}
                        </p>
                      </div>
                    </div>
                  </div>
                ))}
                {activeCases.length === 0 && (breachesQ.data?.items ?? []).length === 0 && (
                  <p className="text-xs text-[var(--ink-muted)]">No active SLA deadlines or SOP breaches in scope.</p>
                )}
              </CardContent>
            </Card>
          </section>
        </>
      )}
    </div>
  );
}
