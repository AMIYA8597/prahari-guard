"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { AuditTimeline } from "@/components/shared/AuditTimeline";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ScoreIndicator } from "@/components/shared/ScoreIndicator";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { describeReasonCode } from "@/lib/constants/reasons";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { PaymentDecisionDetailOutSchema, type PaymentDecisionDetailOut } from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function PaymentDetailPage() {
  const params = useParams<{ paymentId: string }>();
  const paymentId = params.paymentId;
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [reviewChoice, setReviewChoice] = useState<"RELEASE" | "DECLINE" | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);

  const paymentQ = useQuery({
    queryKey: queryKeys.payment(paymentId),
    enabled: hasPermission(me?.permissions, PERMISSIONS.PAYMENTS_READ),
    queryFn: () =>
      apiClient.get<PaymentDecisionDetailOut>(apiPath`/v1/payments/${paymentId}`, {
        schema: PaymentDecisionDetailOutSchema,
      }),
  });

  const reviewMut = useMutation({
    mutationFn: ({ decision, reason }: { decision: "RELEASE" | "DECLINE"; reason: string }) =>
      apiClient.post<PaymentDecisionDetailOut>(
        apiPath`/v1/payments/${paymentId}/review`,
        { decision, reason },
        { schema: PaymentDecisionDetailOutSchema },
      ),
    onSuccess: async () => {
      setReviewChoice(null);
      setReviewError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.payment(paymentId) });
      await queryClient.invalidateQueries({ queryKey: ["payments"] });
    },
    onError: (err) => setReviewError(formatApiErrorMessage(err)),
  });

  if (paymentQ.isLoading) return <LoadingSkeleton rows={6} />;
  if (paymentQ.error) return <ErrorState error={paymentQ.error} onRetry={() => void paymentQ.refetch()} />;
  const dec = paymentQ.data;
  if (!dec) return null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Payment ${dec.txn_ref}`}
        description={`Decision UUID: ${dec.id} · Policy Version: ${dec.policy_version}`}
        badges={<StatusBadge domain="payment" status={dec.state} />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/payments">
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Payments
              </Link>
            </Button>
            {dec.state === "UNDER_REVIEW" && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.PAYMENTS_REVIEW}>
                <Button
                  variant="teal"
                  size="sm"
                  onClick={() => {
                    setReviewError(null);
                    setReviewChoice("RELEASE");
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Release Payment
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => {
                    setReviewError(null);
                    setReviewChoice("DECLINE");
                  }}
                >
                  <XCircle className="h-3.5 w-3.5" />
                  Decline Payment
                </Button>
              </PermissionGate>
            )}
          </div>
        }
      />

      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Card>
          <CardContent className="p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
              1. Model Risk Assessment
            </p>
            <p className="mt-2 text-xl font-bold tabular-nums">
              Payer {(dec.payer_score * 100).toFixed(1)}%
            </p>
            <p className="mt-1 text-xs text-[var(--ink-muted)]">
              {dec.degraded ? "Degraded fallback scoring used" : "Primary scoring path"}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
              2. Policy Engine Outcome
            </p>
            <p className="mt-2 text-xl font-bold font-mono">{dec.action}</p>
            <p className="mt-1 text-xs text-[var(--ink-muted)]">
              Obligations: {dec.obligations.join(", ") || "None"}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
              3. Current Payment State
            </p>
            <div className="mt-2">
              <StatusBadge domain="payment" status={dec.state} />
            </div>
            <p className="mt-2 text-xs text-[var(--ink-muted)] tabular-nums">
              Changed: {formatIstDateTime(dec.state_changed_at, true)}
            </p>
          </CardContent>
        </Card>
      </section>

      <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <ScoreIndicator
          label="Payer Risk Score"
          score={dec.payer_score}
          status={dec.degraded ? "FALLBACK_USED" : "AVAILABLE"}
          timestampLabel={formatIstDateTime(dec.created_at, true)}
        />
        <ScoreIndicator
          label="Beneficiary Risk Score"
          score={dec.payee_score}
          status={dec.payee_score === null || dec.payee_score === undefined ? "UNAVAILABLE" : "AVAILABLE"}
          timestampLabel={formatIstDateTime(dec.created_at, true)}
        />
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Payment Summary & Explanations</CardTitle>
            <CardDescription>Authorised transaction details and triggered policy/model reason codes.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <dl className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <dt className="text-[var(--ink-muted)]">Amount</dt>
                <dd className="mt-0.5 text-base font-bold tabular-nums">{formatPaiseToInr(dec.amount_paise)}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Rail & Version</dt>
                <dd className="mt-0.5 font-mono">{dec.rail} · v{dec.version}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Payer Account</dt>
                <dd className="mt-0.5 font-mono">
                  <Link href={`/dashboard/accounts/${dec.payer_account_id}`} className="text-[var(--brand-cyan)] hover:underline">
                    {dec.payer_account_id}
                  </Link>
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Delay / Release At</dt>
                <dd className="mt-0.5 tabular-nums">{dec.release_at ? formatIstDateTime(dec.release_at) : "—"}</dd>
              </div>
            </dl>

            <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                Reasons ({dec.reason_codes.length})
              </h3>
              {dec.reason_codes.map((code) => {
                const meta = describeReasonCode(code);
                return (
                  <div key={code} className="rounded border border-[var(--border-subtle)] p-2.5 text-xs">
                    <div className="flex justify-between font-semibold">
                      <span>{meta.title}</span>
                      <span className="font-mono text-[10px] text-[var(--ink-muted)]">{code}</span>
                    </div>
                    <p className="mt-1 text-[var(--ink-secondary)]">{meta.explanation}</p>
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>

        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Payment State Timeline</CardTitle>
            <CardDescription>Append-only payment intervention events recorded by Part 1.</CardDescription>
          </CardHeader>
          <CardContent>
            <AuditTimeline
              items={dec.timeline.map((ev) => ({
                id: ev.id,
                title: `${ev.event} (${ev.from_state ?? "INIT"} → ${ev.to_state})`,
                timestamp: ev.recorded_at,
                actor: `${ev.actor_type}:${ev.actor_id}`,
                details: ev.details,
              }))}
            />
          </CardContent>
        </Card>
      </div>

      <ConfirmationDialog
        open={Boolean(reviewChoice)}
        onOpenChange={(open) => {
          if (!open) setReviewChoice(null);
        }}
        title={reviewChoice === "RELEASE" ? "Release Held Payment" : "Decline Held Payment"}
        description="Submit analyst review decision via POST /v1/payments/{id}/review. Mandatory remarks are audited."
        confirmLabel={reviewChoice === "RELEASE" ? "Confirm Release" : "Confirm Decline"}
        variant={reviewChoice === "DECLINE" ? "destructive" : "teal"}
        requireRemarks
        remarksMinLength={5}
        loading={reviewMut.isPending}
        errorMessage={reviewError}
        onConfirm={async (reason) => {
          if (!reviewChoice) return;
          await reviewMut.mutateAsync({ decision: reviewChoice, reason });
        }}
      />
    </div>
  );
}
