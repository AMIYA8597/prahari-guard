"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, FolderSearch, Lock, Network } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { ScoreIndicator } from "@/components/shared/ScoreIndicator";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { describeReasonCode } from "@/lib/constants/reasons";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  AccountNeighbourhoodOutSchema,
  CaseListOutSchema,
  MuleProfileOutSchema,
  type AccountNeighbourhoodOut,
  type CaseListOut,
  type MuleProfileOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function AccountDetailPage() {
  const params = useParams<{ accountId: string }>();
  const accountId = params.accountId;
  const { me, apiClient } = useAuth();

  const canCases = hasPermission(me?.permissions, PERMISSIONS.CASES_READ);
  const canGraph = hasPermission(me?.permissions, PERMISSIONS.GRAPH_READ);
  const canProposeHold = hasPermission(me?.permissions, PERMISSIONS.HOLDS_PROPOSE);

  const profileQ = useQuery({
    queryKey: queryKeys.muleProfile(accountId),
    enabled: canCases,
    queryFn: () =>
      apiClient.get<MuleProfileOut>(apiPath`/v1/accounts/${accountId}/mule-profile`, {
        schema: MuleProfileOutSchema,
      }),
  });

  const graphQ = useQuery({
    queryKey: queryKeys.graphNeighbourhood(accountId, 1, null),
    enabled: canGraph,
    queryFn: () =>
      apiClient.get<AccountNeighbourhoodOut>(apiPath`/v1/graph/accounts/${accountId}/neighbourhood`, {
        query: { hops: 1 },
        schema: AccountNeighbourhoodOutSchema,
      }),
  });

  const casesQ = useQuery({
    queryKey: queryKeys.cases({ scope: "acct-detail", accountId }),
    enabled: canCases,
    queryFn: () =>
      apiClient.get<CaseListOut>("/v1/cases", { query: { limit: 100 }, schema: CaseListOutSchema }),
  });

  if (!canCases) {
    return (
      <PageHeader
        title="Account Detail"
        description="Access denied: cases:read permission is required."
      />
    );
  }

  if (profileQ.isLoading) return <LoadingSkeleton rows={6} />;
  if (profileQ.error) return <ErrorState error={profileQ.error} onRetry={() => void profileQ.refetch()} />;
  const prof = profileQ.data;
  if (!prof) return null;

  const relatedCases = (casesQ.data?.items ?? []).filter((c) => c.subject_account_id === accountId);

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Account ${shortId(prof.account_id)}`}
        description={`Pseudonymous account reference · Institution: ${me?.tenant_code} · Assessed: ${formatIstDateTime(prof.as_of)}`}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/accounts">
                <ArrowLeft className="h-3.5 w-3.5" />
                All Accounts
              </Link>
            </Button>
            {canGraph && (
              <Button variant="teal" size="sm" asChild>
                <Link href={`/dashboard/graph/${prof.account_id}`}>
                  <Network className="h-3.5 w-3.5" />
                  Open Graph Explorer
                </Link>
              </Button>
            )}
            {canProposeHold && (
              <Button variant="outline" size="sm" asChild>
                <Link href={`/dashboard/holds?proposeAccount=${prof.account_id}`}>
                  <Lock className="h-3.5 w-3.5" />
                  Propose Hold
                </Link>
              </Button>
            )}
          </div>
        }
      />

      <ScoreIndicator
        label="Beneficiary Mule Risk Assessment"
        score={prof.score}
        modelVersion={prof.model}
        timestampLabel={`As of ${formatIstDateTime(prof.as_of)}`}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Transaction & Pass-Through Behaviour</CardTitle>
            <CardDescription>Computed behavioural mule features from Part 1 feature snapshot.</CardDescription>
          </CardHeader>
          <CardContent>
            <dl className="grid grid-cols-2 gap-4 text-xs">
              <div>
                <dt className="text-[var(--ink-muted)]">Account Age</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums">{prof.account_age_days} days</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">24h Credits</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums">
                  {prof.credits_24h_count} ({formatPaiseToInr(prof.credits_24h_paise)})
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Distinct Payers (24h)</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums">
                  {prof.distinct_payers_24h} across {prof.distinct_payer_banks_24h} banks
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">1h Pass-Through Ratio</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums">
                  {prof.pass_through_ratio_1h !== null && prof.pass_through_ratio_1h !== undefined
                    ? `${(prof.pass_through_ratio_1h * 100).toFixed(1)}%`
                    : "Unavailable"}
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Median Dwell Time</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums">
                  {prof.median_dwell_minutes !== null && prof.median_dwell_minutes !== undefined
                    ? `${prof.median_dwell_minutes.toFixed(1)} min`
                    : "Unavailable"}
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">30d Credits / Declared Ratio</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums">
                  {formatPaiseToInr(prof.credits_30d_paise, true)} (
                  {prof.declared_ratio_30d !== null && prof.declared_ratio_30d !== undefined
                    ? `${prof.declared_ratio_30d.toFixed(2)}x`
                    : "—"}
                  )
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Dormant Reactivated</dt>
                <dd className="mt-0.5 font-medium">{prof.dormant_reactivated ? "Yes" : "No"}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">New Device Before Burst</dt>
                <dd className="mt-0.5 font-medium">{prof.new_device_before_burst ? "Yes" : "No"}</dd>
              </div>
            </dl>
          </CardContent>
        </Card>

        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Why Is This Account Being Reviewed?</CardTitle>
            <CardDescription>
              Human-readable risk indicators with model provenance. High scores prompt analyst review and are never conclusive proof of fraud.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {prof.top_reasons.length === 0 ? (
              <p className="text-xs text-[var(--ink-muted)]">No elevated mule reason codes recorded.</p>
            ) : (
              prof.top_reasons.map((reason) => {
                const meta = describeReasonCode(reason);
                return (
                  <div key={reason} className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold">{meta.title}</span>
                      <span className="rounded border border-[var(--border-default)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px]">
                        {reason}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-[var(--ink-secondary)]">{meta.explanation}</p>
                    <p className="mt-1 text-[10px] font-mono text-[var(--ink-muted)]">
                      Model: {prof.model} · Evaluated {formatIstDateTime(prof.as_of, true)}
                    </p>
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Connected Entities (1-Hop Neighbourhood)</CardTitle>
            <CardDescription>Bounded snapshot from /v1/graph/accounts/&#123;id&#125;/neighbourhood?hops=1.</CardDescription>
          </CardHeader>
          <CardContent>
            {!canGraph ? (
              <p className="text-xs text-[var(--ink-muted)]">Graph permission (graph:read) not granted.</p>
            ) : graphQ.isLoading ? (
              <LoadingSkeleton rows={3} />
            ) : graphQ.error ? (
              <ErrorState error={graphQ.error} />
            ) : graphQ.data ? (
              <div className="space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span>
                    Nodes: <strong>{graphQ.data.nodes.length}</strong> · Edges:{" "}
                    <strong>{graphQ.data.edges.length}</strong>
                  </span>
                  {graphQ.data.truncated && (
                    <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-900">
                      Bounded / Truncated
                    </span>
                  )}
                </div>
                <div className="max-h-48 space-y-1.5 overflow-y-auto">
                  {graphQ.data.edges.slice(0, 8).map((e) => (
                    <div key={e.txn_id} className="flex items-center justify-between rounded border border-[var(--border-subtle)] px-2.5 py-1.5">
                      <span className="font-mono text-[11px]">
                        {shortId(e.source)} → {shortId(e.target)} ({e.rail})
                      </span>
                      <span className="font-semibold tabular-nums">{formatPaiseToInr(e.amount_paise)}</span>
                    </div>
                  ))}
                </div>
                <Button variant="outline" size="sm" asChild>
                  <Link href={`/dashboard/graph/${prof.account_id}`}>Launch Interactive Graph Explorer</Link>
                </Button>
              </div>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Investigation History</CardTitle>
            <CardDescription>Cases referencing this pseudonymous account.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {relatedCases.length === 0 ? (
              <p className="text-xs text-[var(--ink-muted)]">No open or historical cases linked to this account in recent pages.</p>
            ) : (
              relatedCases.map((c) => (
                <Link
                  key={c.id}
                  href={`/dashboard/investigations/${c.id}`}
                  className="flex items-center justify-between rounded-md border border-[var(--border-subtle)] p-3 hover:bg-[var(--bg-subtle)]"
                >
                  <div className="flex items-center gap-2">
                    <FolderSearch className="h-4 w-4 text-[var(--brand-teal)]" />
                    <div>
                      <p className="text-xs font-semibold">{c.case_number}</p>
                      <p className="text-[11px] text-[var(--ink-muted)]">{c.kind} · Priority {c.priority}</p>
                    </div>
                  </div>
                  <span className="text-xs font-mono">{c.status}</span>
                </Link>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
