"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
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

export default function ModelDetailPage() {
  const params = useParams<{ modelId: string }>();
  const modelId = params.modelId;
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();
  const [promoteOpen, setPromoteOpen] = useState(false);
  const [promoteError, setPromoteError] = useState<string | null>(null);

  const canModels = hasPermission(me?.permissions, PERMISSIONS.ADMIN_MODELS);

  const modelsQ = useQuery({
    queryKey: queryKeys.models(),
    enabled: canModels,
    queryFn: () => apiClient.get<ModelOut[]>("/v1/admin/models", { schema: z.array(ModelOutSchema) }),
  });

  const model = useMemo(
    () => (modelsQ.data ?? []).find((m) => m.id === modelId) ?? null,
    [modelsQ.data, modelId],
  );

  const promoteMut = useMutation({
    mutationFn: () =>
      apiClient.post<ModelOut>(apiPath`/v1/admin/models/${modelId}:promote`, {}, { schema: ModelOutSchema }),
    onSuccess: async () => {
      setPromoteOpen(false);
      setPromoteError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.models() });
    },
    onError: (err) => setPromoteError(formatApiErrorMessage(err)),
  });

  if (!canModels) return <PageHeader title="Model Detail" description="Access denied: admin:models required." />;
  if (modelsQ.isLoading) return <LoadingSkeleton rows={4} />;
  if (modelsQ.error) return <ErrorState error={modelsQ.error} />;
  if (!model) {
    return <ErrorState title="Model not found" error={new Error("Registered model ID was not found.")} />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={`${model.name} @ ${model.version}`}
        description={`Kind: ${model.kind} · Format: ${model.format} · Feature Schema: ${model.feature_schema_version}`}
        badges={<StatusBadge domain="model" status={model.status} />}
        actions={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/models">
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Models
              </Link>
            </Button>
            {model.status !== "CHAMPION" && (
              <Button size="sm" variant="teal" onClick={() => setPromoteOpen(true)}>
                <CheckCircle2 className="h-3.5 w-3.5" />
                Promote Champion
              </Button>
            )}
          </div>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Registry Metadata & Evaluation Metrics</CardTitle>
          <CardDescription>Immutable artifact metadata stored in <code className="font-mono">prahari.models</code>.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-xs">
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <dt className="text-[var(--ink-muted)]">Artifact SHA-256</dt>
              <dd className="mt-0.5 font-mono break-all">{model.artifact_sha256 ?? "Builtin YAML"}</dd>
            </div>
            <div>
              <dt className="text-[var(--ink-muted)]">Artifact URI</dt>
              <dd className="mt-0.5 font-mono break-all">{model.artifact_uri ?? "—"}</dd>
            </div>
            <div>
              <dt className="text-[var(--ink-muted)]">Created At</dt>
              <dd className="mt-0.5 tabular-nums">{formatIstDateTime(model.created_at)}</dd>
            </div>
            <div>
              <dt className="text-[var(--ink-muted)]">Promoted At</dt>
              <dd className="mt-0.5 tabular-nums">{formatIstDateTime(model.promoted_at)}</dd>
            </div>
          </dl>

          <div className="border-t border-[var(--border-subtle)] pt-3">
            <p className="font-semibold text-[var(--ink-muted)]">Recorded Metrics</p>
            <pre className="mt-2 overflow-x-auto rounded bg-[var(--bg-subtle)] p-3 font-mono text-xs">
              {JSON.stringify(model.metrics, null, 2)}
            </pre>
          </div>
        </CardContent>
      </Card>

      <ConfirmationDialog
        open={promoteOpen}
        onOpenChange={setPromoteOpen}
        title="Promote Model to Champion"
        description="Promotes this registered model version as the active champion for scoring."
        confirmLabel="Promote"
        variant="teal"
        loading={promoteMut.isPending}
        errorMessage={promoteError}
        onConfirm={async () => {
          await promoteMut.mutateAsync();
        }}
      />
    </div>
  );
}
