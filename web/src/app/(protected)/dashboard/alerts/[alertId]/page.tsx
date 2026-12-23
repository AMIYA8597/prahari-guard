"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, FolderPlus, FolderSearch, Network } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { ScoreIndicator } from "@/components/shared/ScoreIndicator";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { describeReasonCode } from "@/lib/constants/reasons";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  AlertOutSchema,
  CaseOutSchema,
  MuleProfileOutSchema,
  PaymentDecisionDetailOutSchema,
  type AlertOut,
  type CaseOut,
  type MuleProfileOut,
  type PaymentDecisionDetailOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function AlertDetailPage() {
  const params = useParams<{ alertId: string }>();
  const router = useRouter();
  const alertId = params.alertId;
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();
  const [dismissOpen, setDismissOpen] = useState(false);
  const [dismissError, setDismissError] = useState<string | null>(null);
  const [createCaseError, setCreateCaseError] = useState<string | null>(null);

  const alertsQ = useQuery({
    queryKey: queryKeys.alertDetail(alertId),
    enabled: hasPermission(me?.permissions, PERMISSIONS.ALERTS_READ),
    queryFn: () =>
      apiClient.get<AlertOut>(apiPath`/v1/alerts/${alertId}`, { schema: AlertOutSchema }),
  });

  const alert = alertsQ.data ?? null;

  const createCaseMut = useMutation({
    mutationFn: () =>
      apiClient.post<CaseOut>(
        "/v1/cases",
        {
          kind: alert?.kind === "PAYER_APP_RISK" ? "APP_VICTIM" : "MULE_SUSPECT",
          priority: alert?.severity === "CRITICAL" ? 1 : alert?.severity === "HIGH" ? 2 : 3,
          subject_account_id: alert?.subject_account_id ?? null,
          alert_id: alertId,
        },
        { schema: CaseOutSchema },
      ),
    onSuccess: async (created) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.alertDetail(alertId) });
      await queryClient.invalidateQueries({ queryKey: ["cases"] });
      router.push(`/dashboard/investigations/${created.id}`);
    },
    // Shown inline: the dismiss dialog (and its error slot) is closed when promoting.
    onError: (err) => setCreateCaseError(formatApiErrorMessage(err)),
  });

  const paymentQ = useQuery({
    queryKey: queryKeys.payment(alert?.decision_id ?? "none"),
    enabled: Boolean(alert?.decision_id && hasPermission(me?.permissions, PERMISSIONS.PAYMENTS_READ)),
    queryFn: () =>
      apiClient.get<PaymentDecisionDetailOut>(apiPath`/v1/payments/${alert!.decision_id}`, {
        schema: PaymentDecisionDetailOutSchema,
      }),
  });

  const muleQ = useQuery({
    queryKey: queryKeys.muleProfile(alert?.subject_account_id ?? "none"),
    enabled: Boolean(alert?.subject_account_id && hasPermission(me?.permissions, PERMISSIONS.CASES_READ)),
    queryFn: () =>
      apiClient.get<MuleProfileOut>(apiPath`/v1/accounts/${alert!.subject_account_id}/mule-profile`, {
        schema: MuleProfileOutSchema,
      }),
  });

  const dismissMut = useMutation({
    mutationFn: (reason: string) =>
      apiClient.post<AlertOut>(apiPath`/v1/alerts/${alertId}:dismiss`, { reason }, { schema: AlertOutSchema }),
    onSuccess: async () => {
      setDismissOpen(false);
      setDismissError(null);
      await queryClient.invalidateQueries({ queryKey: ["alerts"] });
    },
    onError: (err) => setDismissError(formatApiErrorMessage(err)),
  });

  if (alertsQ.isLoading) return <LoadingSkeleton rows={6} />;
  if (alertsQ.error) return <ErrorState error={alertsQ.error} onRetry={() => void alertsQ.refetch()} />;
  if (!alert) {
    return (
      <div className="space-y-4">
        <Button variant="outline" size="sm" asChild>
          <Link href="/dashboard/alerts">
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Alerts
          </Link>
        </Button>
        <ErrorState
          title="Alert not found"
          error={new Error("Alert not found in current tenant scope (or outside first 200 items).")}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Alert ${shortId(alert.id)}`}
        description={`Deduplication key: ${alert.dedupe_key} · Institution: ${me?.tenant_code}`}
        badges={
          <>
            <StatusBadge domain="alert" status={alert.status} />
            <RiskBadge band={alert.severity} score={alert.score} showScore />
          </>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/alerts">
                <ArrowLeft className="h-3.5 w-3.5" />
                All Alerts
              </Link>
            </Button>
            {alert.case_id && (
              <Button variant="teal" size="sm" asChild>
                <Link href={`/dashboard/investigations/${alert.case_id}`}>
                  <FolderSearch className="h-3.5 w-3.5" />
                  Open Linked Case
                </Link>
              </Button>
            )}
            {alert.subject_account_id && (
              <Button variant="outline" size="sm" asChild>
                <Link href={`/dashboard/graph/${alert.subject_account_id}`}>
                  <Network className="h-3.5 w-3.5" />
                  Explore Graph
                </Link>
              </Button>
            )}
            {!alert.case_id && alert.status === "OPEN" && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.CASES_WRITE}>
                <Button
                  variant="teal"
                  size="sm"
                  onClick={() => {
                    setCreateCaseError(null);
                    createCaseMut.mutate();
                  }}
                  disabled={createCaseMut.isPending}
                >
                  <FolderPlus className="h-3.5 w-3.5" />
                  {createCaseMut.isPending ? "Creating Case..." : "Promote to Case"}
                </Button>
              </PermissionGate>
            )}
            {alert.status === "OPEN" && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.CASES_WRITE}>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setDismissError(null);
                    setDismissOpen(true);
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Mark Reviewed / Dismiss
                </Button>
              </PermissionGate>
            )}
          </div>
        }
      />

      {createCaseError && (
        <div
          role="alert"
          className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900 dark:border-red-800 dark:bg-red-950/60 dark:text-red-200"
        >
          Could not promote this alert to a case: {createCaseError}
        </div>
      )}

      <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <ScoreIndicator
          label="Payer APP Scam Risk Assessment"
          score={paymentQ.data?.payer_score ?? (alert.kind === "PAYER_APP_RISK" ? alert.score : null)}
          status={paymentQ.data?.degraded ? "FALLBACK_USED" : paymentQ.data || alert.kind === "PAYER_APP_RISK" ? "AVAILABLE" : "UNAVAILABLE"}
          modelVersion={paymentQ.data ? `Policy ${paymentQ.data.policy_version}` : undefined}
          timestampLabel={paymentQ.data ? formatIstDateTime(paymentQ.data.created_at, true) : undefined}
        />
        <ScoreIndicator
          label="Beneficiary Mule Risk Assessment"
          score={muleQ.data?.score ?? paymentQ.data?.payee_score ?? (alert.kind === "PAYEE_MULE_RISK" ? alert.score : null)}
          status={muleQ.data ? "AVAILABLE" : muleQ.isError ? "UNAVAILABLE" : alert.kind === "PAYEE_MULE_RISK" ? "AVAILABLE" : "UNAVAILABLE"}
          modelVersion={muleQ.data?.model}
          timestampLabel={muleQ.data ? formatIstDateTime(muleQ.data.as_of, true) : undefined}
        />
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader>
            <CardTitle>Alert Summary & Signal Explanations</CardTitle>
            <CardDescription>
              Model and policy reason codes translated to analyst-readable indicators. Scores are risk indicators, not proof of fraud.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <dl className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
              <div>
                <dt className="text-[var(--ink-muted)]">Alert ID</dt>
                <dd className="mt-0.5 font-mono">{alert.id}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Created Timestamp</dt>
                <dd className="mt-0.5 tabular-nums">{formatIstDateTime(alert.created_at)}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Subject Account</dt>
                <dd className="mt-0.5 font-mono">
                  {alert.subject_account_id ? (
                    <Link href={`/dashboard/accounts/${alert.subject_account_id}`} className="text-[var(--brand-cyan)] hover:underline">
                      {alert.subject_account_id}
                    </Link>
                  ) : (
                    "None linked"
                  )}
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Associated Payment</dt>
                <dd className="mt-0.5 font-mono">
                  {alert.decision_id ? (
                    <Link href={`/dashboard/payments/${alert.decision_id}`} className="text-[var(--brand-cyan)] hover:underline">
                      {alert.decision_id}
                    </Link>
                  ) : (
                    "None linked"
                  )}
                </dd>
              </div>
            </dl>

            <div className="space-y-2 border-t border-[var(--border-subtle)] pt-4">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                Triggered Reason Signals ({alert.reason_codes.length})
              </h3>
              {alert.reason_codes.length === 0 ? (
                <p className="text-xs text-[var(--ink-muted)]">No reason codes attached to this alert record.</p>
              ) : (
                <div className="space-y-2">
                  {alert.reason_codes.map((code) => {
                    const meta = describeReasonCode(code);
                    return (
                      <div key={code} className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 p-3">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold">{meta.title}</span>
                          <span className="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 text-[10px] font-mono border border-[var(--border-default)]">
                            {code}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-[var(--ink-secondary)]">{meta.explanation}</p>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <div className="space-y-6 lg:col-span-5">
          <Card>
            <CardHeader>
              <CardTitle>Payer Transaction Context</CardTitle>
              <CardDescription>Linked payment decision details from /v1/payments/&#123;id&#125;.</CardDescription>
            </CardHeader>
            <CardContent>
              {!alert.decision_id ? (
                <p className="text-xs text-[var(--ink-muted)]">This alert is not bound to a single payment decision.</p>
              ) : paymentQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : paymentQ.error ? (
                <ErrorState error={paymentQ.error} />
              ) : paymentQ.data ? (
                <dl className="space-y-2 text-xs">
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Transaction Ref</dt>
                    <dd className="font-mono">{paymentQ.data.txn_ref}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Amount</dt>
                    <dd className="font-semibold tabular-nums">{formatPaiseToInr(paymentQ.data.amount_paise)}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Rail / Action</dt>
                    <dd className="font-mono">{paymentQ.data.rail} · {paymentQ.data.action}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Payment State</dt>
                    <dd><StatusBadge domain="payment" status={paymentQ.data.state} /></dd>
                  </div>
                  <div className="pt-2">
                    <Button variant="outline" size="sm" asChild className="w-full">
                      <Link href={`/dashboard/payments/${paymentQ.data.id}`}>Open Payment Review</Link>
                    </Button>
                  </div>
                </dl>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Beneficiary Mule Intelligence</CardTitle>
              <CardDescription>Latest snapshot from /v1/accounts/&#123;id&#125;/mule-profile.</CardDescription>
            </CardHeader>
            <CardContent>
              {!alert.subject_account_id ? (
                <p className="text-xs text-[var(--ink-muted)]">No subject account attached.</p>
              ) : muleQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : muleQ.error ? (
                <p className="text-xs text-[var(--ink-muted)]">
                  Mule profile unavailable ({formatApiErrorMessage(muleQ.error)}).
                </p>
              ) : muleQ.data ? (
                <dl className="space-y-2 text-xs">
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Account Age</dt>
                    <dd className="tabular-nums">{muleQ.data.account_age_days} days</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">24h Credits / Payers</dt>
                    <dd className="tabular-nums">
                      {muleQ.data.credits_24h_count} txns · {muleQ.data.distinct_payers_24h} payers ({muleQ.data.distinct_payer_banks_24h} banks)
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">1h Pass-Through Ratio</dt>
                    <dd className="tabular-nums">
                      {muleQ.data.pass_through_ratio_1h !== null && muleQ.data.pass_through_ratio_1h !== undefined
                        ? `${(muleQ.data.pass_through_ratio_1h * 100).toFixed(1)}%`
                        : "Unavailable"}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[var(--ink-muted)]">Median Dwell</dt>
                    <dd className="tabular-nums">
                      {muleQ.data.median_dwell_minutes !== null && muleQ.data.median_dwell_minutes !== undefined
                        ? `${muleQ.data.median_dwell_minutes.toFixed(1)} min`
                        : "Unavailable"}
                    </dd>
                  </div>
                  <div className="pt-2">
                    <Button variant="outline" size="sm" asChild className="w-full">
                      <Link href={`/dashboard/accounts/${muleQ.data.account_id}`}>Open Full Account Profile</Link>
                    </Button>
                  </div>
                </dl>
              ) : null}
            </CardContent>
          </Card>
        </div>
      </div>

      <ConfirmationDialog
        open={dismissOpen}
        onOpenChange={setDismissOpen}
        title="Dismiss Alert"
        description="Confirm alert dismissal with audit remarks."
        confirmLabel="Dismiss Alert"
        requireRemarks
        loading={dismissMut.isPending}
        errorMessage={dismissError}
        onConfirm={async (reason) => {
          await dismissMut.mutateAsync(reason);
        }}
      />
    </div>
  );
}
