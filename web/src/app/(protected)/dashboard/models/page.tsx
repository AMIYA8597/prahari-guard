"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, CheckCircle2, Cpu, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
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
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { ModelOutSchema, type ModelOut } from "@/types/api/contracts";
import { z } from "zod";
import { apiPath } from "@/lib/api/path";

interface AiArtifactsResponse {
  evaluationSummary: {
    generated_at_utc?: string;
    payer_latency_cpu?: Record<string, number>;
    payer_ablation?: {
      model_version?: string;
      baseline_ladder?: Record<string, Record<string, number>>;
    };
    graph_and_hybrid_ablation?: {
      best_model?: string;
      ablations?: Record<string, Record<string, number>>;
      graph_benchmarks?: Record<string, Record<string, number>>;
    };
  } | null;
  driftReport: {
    model_name?: string;
    model_version?: string;
    generated_at?: string;
    overall_status?: string;
    data_drift?: {
      reference_rows?: number;
      current_rows?: number;
      max_psi?: number;
      overall_severity?: string;
      drifted_features?: string[];
      features?: Array<{
        feature: string;
        psi: number;
        ks_stat: number;
        missingness_delta: number;
        severity: string;
      }>;
    };
    prediction_drift?: {
      score_psi?: number;
      alert_rate_ref?: number;
      alert_rate_cur?: number;
      severity?: string;
    };
    concept_drift?: {
      status?: string;
      reference_pr_auc?: number;
      current_pr_auc?: number;
      pr_auc_drop?: number;
      message?: string;
    };
    retraining_recommendation?: {
      recommended?: boolean;
      requires_human_approval?: boolean;
      auto_retrain_triggered?: boolean;
      reasons?: string[];
      suggested_actions?: string[];
    };
  } | null;
  manifests: Array<{
    model_name?: string;
    model_version?: string;
    model_type?: string;
    kind?: string;
    dataset_version?: string;
    feature_schema_version?: string;
    approval_state?: string;
    metrics?: Record<string, number>;
  }>;
}

export default function ModelsPage() {
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();
  const [promoteTarget, setPromoteTarget] = useState<ModelOut | null>(null);
  const [promoteError, setPromoteError] = useState<string | null>(null);

  const canModels = hasPermission(me?.permissions, PERMISSIONS.ADMIN_MODELS);
  const canReports = hasPermission(me?.permissions, PERMISSIONS.REPORTS_READ);

  const modelsQ = useQuery({
    queryKey: queryKeys.models(),
    enabled: canModels,
    queryFn: () => apiClient.get<ModelOut[]>("/v1/admin/models", { schema: z.array(ModelOutSchema) }),
  });

  const artifactsQ = useQuery({
    queryKey: ["ai-artifacts"],
    queryFn: async () => {
      const res = await fetch("/api/ai-artifacts", { cache: "no-store" });
      if (!res.ok) throw new Error("Failed to load Part 2 AI artifacts");
      return (await res.json()) as AiArtifactsResponse;
    },
  });

  const promoteMut = useMutation({
    mutationFn: (modelId: string) =>
      apiClient.post<ModelOut>(apiPath`/v1/admin/models/${modelId}:promote`, {}, { schema: ModelOutSchema }),
    onSuccess: async () => {
      setPromoteTarget(null);
      setPromoteError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.models() });
    },
    onError: (err) => setPromoteError(formatApiErrorMessage(err)),
  });

  if (!canModels && !canReports) {
    return (
      <PageHeader
        title="Model Intelligence"
        description="Access denied: requires admin:models or reports:read permission."
      />
    );
  }

  const evalSum = artifactsQ.data?.evaluationSummary;
  const drift = artifactsQ.data?.driftReport;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Model Intelligence & Drift Monitoring"
        description="Live Part 1 model registry inventory combined with Part 2 ScamWorld evaluation benchmarks, calibration checks, and PSI/KS/concept drift artifacts."
      />

      <div className="rounded-md border border-amber-300 bg-amber-50/70 px-4 py-2.5 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
        <strong>Dataset Disclosure:</strong> Part 2 evaluation and drift metrics below come directly from synthetic{" "}
        <code className="font-mono">ScamWorld</code> offline benchmark artifacts (<code className="font-mono">ai/artifacts/reports/</code>) and do not represent live banking production accuracy.
      </div>

      {canModels && (
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-[var(--brand-teal)]" />
              <CardTitle>Part 1 Registered Models (<code className="font-mono">/v1/admin/models</code>)</CardTitle>
            </div>
            <CardDescription>Live model inventory registered in Part 1 database.</CardDescription>
          </CardHeader>
          <CardContent>
            {modelsQ.isLoading ? (
              <LoadingSkeleton rows={3} />
            ) : modelsQ.error ? (
              <ErrorState error={modelsQ.error} />
            ) : (modelsQ.data?.length ?? 0) === 0 ? (
              <p className="text-xs text-[var(--ink-muted)]">No models registered yet in Part 1 registry.</p>
            ) : (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {modelsQ.data?.map((m) => (
                  <div key={m.id} className="rounded-lg border border-[var(--border-default)] p-4 space-y-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <Link
                          href={`/dashboard/models/${m.id}`}
                          className="text-sm font-semibold text-[var(--brand-cyan)] hover:underline"
                        >
                          {m.name}@{m.version}
                        </Link>
                        <p className="text-[11px] font-mono text-[var(--ink-muted)]">
                          {m.kind} · {m.format} · schema {m.feature_schema_version}
                        </p>
                      </div>
                      <StatusBadge domain="model" status={m.status} />
                    </div>
                    <p className="text-[11px] text-[var(--ink-muted)] tabular-nums">
                      Registered {formatIstDateTime(m.created_at, true)}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" variant="outline" asChild>
                        <Link href={`/dashboard/models/${m.id}`}>
                          Model Details
                          <ArrowUpRight className="h-3 w-3" />
                        </Link>
                      </Button>
                      {m.status !== "CHAMPION" && (
                        <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.ADMIN_MODELS}>
                          <Button
                            size="sm"
                            variant="teal"
                            onClick={() => {
                              setPromoteError(null);
                              setPromoteTarget(m);
                            }}
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Promote to Champion
                          </Button>
                        </PermissionGate>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {evalSum && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Part 2 Payer Ablation Ladder (Synthetic ScamWorld)</CardTitle>
              <CardDescription>
                CPU Latency p50={evalSum.payer_latency_cpu?.p50_ms?.toFixed(2)} ms · p95=
                {evalSum.payer_latency_cpu?.p95_ms?.toFixed(2)} ms
              </CardDescription>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                    <th className="py-2">Model</th>
                    <th className="py-2">PR-AUC</th>
                    <th className="py-2">Brier</th>
                    <th className="py-2">ECE</th>
                    <th className="py-2">Hard-Neg FPR</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                  {Object.entries(evalSum.payer_ablation?.baseline_ladder ?? {}).map(([name, m]) => (
                    <tr key={name}>
                      <td className="py-2 font-sans font-medium">{name}</td>
                      <td className="py-2">{m.pr_auc?.toFixed(4)}</td>
                      <td className="py-2">{m.brier_score?.toFixed(4)}</td>
                      <td className="py-2">{m.ece?.toFixed(4)}</td>
                      <td className="py-2">{m.hard_negative_fpr?.toFixed(4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Part 2 Mule & GNN Ablation (Synthetic ScamWorld)</CardTitle>
              <CardDescription>
                Selected best hybrid: <code className="font-mono">{evalSum.graph_and_hybrid_ablation?.best_model}</code>
              </CardDescription>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                    <th className="py-2">Variant</th>
                    <th className="py-2">Calibrated PR-AUC</th>
                    <th className="py-2">Brier</th>
                    <th className="py-2">Features</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                  {Object.entries(evalSum.graph_and_hybrid_ablation?.ablations ?? {}).map(([name, m]) => (
                    <tr key={name}>
                      <td className="py-2 font-sans font-medium">{name}</td>
                      <td className="py-2">{m.calibrated_pr_auc?.toFixed(4)}</td>
                      <td className="py-2">{m.brier_score?.toFixed(4)}</td>
                      <td className="py-2">{m.n_features}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </div>
      )}

      {drift && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Drift & Health Report ({drift.model_name} · {drift.model_version})</CardTitle>
                <CardDescription>
                  Ref rows: {drift.data_drift?.reference_rows} · Cur rows: {drift.data_drift?.current_rows} · Generated{" "}
                  {formatIstDateTime(drift.generated_at, true)}
                </CardDescription>
              </div>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-red-300 bg-red-50 px-3 py-1 text-xs font-semibold text-red-900">
                <ShieldAlert className="h-3.5 w-3.5" />
                Overall: {drift.overall_status}
              </span>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs">
              <div className="rounded border border-[var(--border-subtle)] p-3">
                <p className="text-[var(--ink-muted)]">Data Drift (Max PSI)</p>
                <p className="mt-1 font-mono text-base font-semibold">
                  {drift.data_drift?.max_psi?.toFixed(4)} ({drift.data_drift?.overall_severity})
                </p>
              </div>
              <div className="rounded border border-[var(--border-subtle)] p-3">
                <p className="text-[var(--ink-muted)]">Prediction Drift (Score PSI)</p>
                <p className="mt-1 font-mono text-base font-semibold">
                  {drift.prediction_drift?.score_psi?.toFixed(4)} ({drift.prediction_drift?.severity})
                </p>
              </div>
              <div className="rounded border border-[var(--border-subtle)] p-3">
                <p className="text-[var(--ink-muted)]">Concept Drift (Labeled)</p>
                <p className="mt-1 font-mono text-base font-semibold">
                  PR-AUC Drop {drift.concept_drift?.pr_auc_drop?.toFixed(4)} ({drift.concept_drift?.status})
                </p>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                    <th className="py-2">Feature</th>
                    <th className="py-2">PSI</th>
                    <th className="py-2">KS Stat</th>
                    <th className="py-2">Missingness Delta</th>
                    <th className="py-2">Severity</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                  {(drift.data_drift?.features ?? []).map((f) => (
                    <tr key={f.feature}>
                      <td className="py-2">{f.feature}</td>
                      <td className="py-2">{f.psi.toFixed(4)}</td>
                      <td className="py-2">{f.ks_stat.toFixed(4)}</td>
                      <td className="py-2">{f.missingness_delta.toFixed(4)}</td>
                      <td className="py-2 font-sans font-medium">{f.severity}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {drift.retraining_recommendation && (
              <div className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 text-xs space-y-1">
                <p className="font-semibold">
                  Governed Retraining Recommendation: {drift.retraining_recommendation.recommended ? "Recommended" : "Not Needed"}{" "}
                  (auto_retrain_triggered=false, requires_human_approval=true)
                </p>
                <p className="text-[var(--ink-secondary)]">
                  Reasons: {drift.retraining_recommendation.reasons?.join("; ")}
                </p>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      <ConfirmationDialog
        open={Boolean(promoteTarget)}
        onOpenChange={(open) => {
          if (!open) setPromoteTarget(null);
        }}
        title="Promote Model to Champion"
        description={`Confirm promotion of ${promoteTarget?.name}@${promoteTarget?.version} via POST /v1/admin/models/{id}:promote.`}
        confirmLabel="Promote Model"
        variant="teal"
        loading={promoteMut.isPending}
        errorMessage={promoteError}
        onConfirm={async () => {
          if (!promoteTarget) return;
          await promoteMut.mutateAsync(promoteTarget.id);
        }}
      />
    </div>
  );
}
