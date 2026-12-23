"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, Download, ExternalLink, GitBranch, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  TraceOutSchema,
  TraceRecommendationsListOutSchema,
  type TraceOut,
  type TraceRecommendationOut,
  type TraceRecommendationsListOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function TraceDetailPage() {
  const params = useParams<{ traceId: string }>();
  const traceId = params.traceId;
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [actionRec, setActionRec] = useState<{ rec: TraceRecommendationOut; mode: "accept" | "reject" } | null>(
    null,
  );
  const [actionError, setActionError] = useState<string | null>(null);

  const canRead = hasPermission(me?.permissions, PERMISSIONS.TRACES_READ);

  const traceQ = useQuery({
    queryKey: queryKeys.trace(traceId),
    enabled: canRead,
    queryFn: () => apiClient.get<TraceOut>(apiPath`/v1/traces/${traceId}`, { schema: TraceOutSchema }),
  });

  const recsQ = useQuery({
    queryKey: queryKeys.traceRecs(traceId),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<TraceRecommendationsListOut>(apiPath`/v1/traces/${traceId}/recommendations`, {
        schema: TraceRecommendationsListOutSchema,
      }),
  });

  const actMut = useMutation({
    mutationFn: ({ recId, mode, reason }: { recId: string; mode: "accept" | "reject"; reason: string }) => {
      if (mode === "accept") {
        return apiClient.post(apiPath`/v1/trace-recommendations/${recId}:accept`, {});
      }
      return apiClient.post(apiPath`/v1/trace-recommendations/${recId}:reject`, { reason });
    },
    onSuccess: async () => {
      setActionRec(null);
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.traceRecs(traceId) });
      await queryClient.invalidateQueries({ queryKey: ["holds"] });
    },
    onError: (err) => setActionError(formatApiErrorMessage(err)),
  });

  const hopGroups = useMemo(() => {
    const groups = new Map<number, TraceRecommendationOut[]>();
    for (const r of recsQ.data?.items ?? []) {
      const list = groups.get(r.hop) ?? [];
      list.push(r);
      groups.set(r.hop, list);
    }
    return Array.from(groups.entries()).sort((a, b) => a[0] - b[0]);
  }, [recsQ.data]);

  const handleExportTrace = () => {
    if (!traceQ.data) return;
    const exportPayload = {
      trace: traceQ.data,
      recommendations: recsQ.data?.items ?? [],
      exported_at: new Date().toISOString(),
      limitations:
        "Recoverable amounts are taint-model estimates based on observed ledger snapshots, not guaranteed bank recoveries.",
    };
    const blob = new Blob([JSON.stringify(exportPayload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `prahari-trace-${shortId(traceId, 8, 0)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!canRead) return <PageHeader title="Fund Trace" description="Access denied: traces:read required." />;
  if (traceQ.isLoading) return <LoadingSkeleton rows={6} />;
  if (traceQ.error) return <ErrorState error={traceQ.error} onRetry={() => void traceQ.refetch()} />;
  const tr = traceQ.data;
  if (!tr) return null;

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Fund Trace ${shortId(tr.id)}`}
        description={`Strategy: ${tr.strategy} · Complaint: ${shortId(tr.complaint_id)} · Started: ${formatIstDateTime(tr.started_at)}`}
        badges={<StatusBadge domain="trace" status={tr.status} />}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/fund-tracing">
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Fund Tracing
              </Link>
            </Button>
            <Button variant="outline" size="sm" onClick={handleExportTrace}>
              <Download className="h-3.5 w-3.5" />
              Export Trace JSON
            </Button>
          </div>
        }
      />

      {tr.truncated && (
        <div role="status" className="rounded-md border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-950">
          Trace Truncation Notice: Downstream graph traversal hit configured hop/branch bounds. Additional un-traversed paths may exist.
        </div>
      )}

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Originating Seed Amount</p>
            <p className="mt-1 text-xl font-bold tabular-nums">{formatPaiseToInr(tr.total_seed_paise)}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Estimated Tainted Recoverable*</p>
            <p className="mt-1 text-xl font-bold tabular-nums text-[var(--brand-teal)]">
              {formatPaiseToInr(tr.total_recoverable_paise)}
            </p>
            <p className="mt-1 text-[10px] text-[var(--ink-muted)]">
              *Model estimate only; actual recovery depends on balance & holds.
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Exited / Cash-Out</p>
            <p className="mt-1 text-xl font-bold tabular-nums text-orange-700">
              {formatPaiseToInr(tr.total_exited_paise)}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Untraceable</p>
            <p className="mt-1 text-xl font-bold tabular-nums text-[var(--ink-secondary)]">
              {formatPaiseToInr(tr.total_untraceable_paise)}
            </p>
          </CardContent>
        </Card>
      </section>

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <GitBranch className="h-4 w-4 text-[var(--brand-teal)]" />
            <CardTitle>Hop-by-Hop Downstream Flow & Hold Recommendations</CardTitle>
          </div>
          <CardDescription>
            Tenant-scoped recovery recommendations ranked by priority. Accepting a recommendation proposes a temporary hold via Part 1.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          {recsQ.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : recsQ.error ? (
            <ErrorState error={recsQ.error} />
          ) : hopGroups.length === 0 ? (
            <p className="text-xs text-[var(--ink-muted)]">
              No tenant-scoped downstream hold recommendations were generated for this trace.
            </p>
          ) : (
            <div className="space-y-4">
              {hopGroups.map(([hop, list]) => (
                <div key={hop} className="rounded-lg border border-[var(--border-default)] p-4 space-y-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                    Hop {hop} ({list.length} {list.length === 1 ? "account" : "accounts"})
                  </h3>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {list.map((rec) => (
                      <div
                        key={rec.id}
                        className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 p-3.5 space-y-2.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono text-xs font-semibold">
                            Rank #{rec.rank} · Acct{" "}
                            <Link
                              href={`/dashboard/accounts/${rec.account_id}`}
                              className="text-[var(--brand-cyan)] hover:underline"
                            >
                              {shortId(rec.account_id)}
                            </Link>
                          </span>
                          <StatusBadge domain="recommendation" status={rec.status} />
                        </div>

                        <div className="grid grid-cols-2 gap-2 text-xs">
                          <div>
                            <span className="text-[var(--ink-muted)]">Tainted Inflow:</span>
                            <p className="font-semibold tabular-nums">{formatPaiseToInr(rec.tainted_paise)}</p>
                          </div>
                          <div>
                            <span className="text-[var(--ink-muted)]">Est. Recoverable:</span>
                            <p className="font-semibold tabular-nums text-[var(--brand-teal)]">
                              {formatPaiseToInr(rec.recoverable_paise)}
                            </p>
                          </div>
                        </div>

                        <p className="text-[11px] tabular-nums text-[var(--ink-muted)]">
                          First arrival: {formatIstDateTime(rec.first_arrival_at)}
                        </p>

                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          {rec.hold_id && (
                            <Button size="sm" variant="outline" asChild>
                              <Link href={`/dashboard/holds/${rec.hold_id}`}>
                                View Proposed Hold
                                <ExternalLink className="h-3 w-3" />
                              </Link>
                            </Button>
                          )}
                          {rec.status === "PENDING" && (
                            <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.TRACES_ACT}>
                              <Button
                                size="sm"
                                variant="teal"
                                onClick={() => {
                                  setActionError(null);
                                  setActionRec({ rec, mode: "accept" });
                                }}
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Accept & Propose Hold
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => {
                                  setActionError(null);
                                  setActionRec({ rec, mode: "reject" });
                                }}
                              >
                                <XCircle className="h-3.5 w-3.5" />
                                Reject
                              </Button>
                            </PermissionGate>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <ConfirmationDialog
        open={Boolean(actionRec)}
        onOpenChange={(open) => {
          if (!open) setActionRec(null);
        }}
        title={
          actionRec?.mode === "accept"
            ? "Accept Trace Recommendation & Propose Hold"
            : "Reject Trace Recommendation"
        }
        description={
          actionRec?.mode === "accept"
            ? `Creates a PROPOSED temporary hold on account ${shortId(actionRec?.rec.account_id)} for ${formatPaiseToInr(actionRec?.rec.recoverable_paise)}. Requires Nodal Officer approval before activation.`
            : "Confirm rejection of this recovery recommendation with remarks."
        }
        confirmLabel={actionRec?.mode === "accept" ? "Propose Hold" : "Reject"}
        variant={actionRec?.mode === "reject" ? "destructive" : "teal"}
        requireRemarks={actionRec?.mode === "reject"}
        loading={actMut.isPending}
        errorMessage={actionError}
        onConfirm={async (reason) => {
          if (!actionRec) return;
          await actMut.mutateAsync({ recId: actionRec.rec.id, mode: actionRec.mode, reason });
        }}
      />
    </div>
  );
}
