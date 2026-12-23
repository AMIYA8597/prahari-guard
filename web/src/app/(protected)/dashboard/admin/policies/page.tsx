"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Eye, Play, ShieldCheck } from "lucide-react";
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
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { PolicyOutSchema, type PolicyOut } from "@/types/api/contracts";
import { z } from "zod";
import { apiPath } from "@/lib/api/path";

export default function AdminPoliciesPage() {
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();
  const [opTarget, setOpTarget] = useState<{ version: string; op: "simulate" | "shadow" | "approve" | "activate" } | null>(
    null,
  );
  const [opError, setOpError] = useState<string | null>(null);

  const canPolicies = hasPermission(me?.permissions, PERMISSIONS.ADMIN_POLICIES);

  const policiesQ = useQuery({
    queryKey: queryKeys.policies(),
    enabled: canPolicies,
    queryFn: () =>
      apiClient.get<PolicyOut[]>("/v1/admin/policies", { schema: z.array(PolicyOutSchema) }),
  });

  const opMut = useMutation({
    mutationFn: ({ version, op }: { version: string; op: "simulate" | "shadow" | "approve" | "activate" }) =>
      apiClient.post<PolicyOut>(apiPath`/v1/admin/policies/${version}:${op}`, {}, { schema: PolicyOutSchema }),
    onSuccess: async () => {
      setOpTarget(null);
      setOpError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.policies() });
    },
    onError: (err) => setOpError(formatApiErrorMessage(err)),
  });

  if (!canPolicies) {
    return (
      <PageHeader
        title="Policy Management"
        description="Access denied: admin:policies permission is required."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Configurable Risk Policy DSL"
        description="Inspect versioned payment intervention policies, run shadow/simulation checks, and execute maker-checker approvals."
      />

      {policiesQ.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : policiesQ.error ? (
        <ErrorState error={policiesQ.error} onRetry={() => void policiesQ.refetch()} />
      ) : (policiesQ.data?.length ?? 0) === 0 ? (
        <Card>
          <CardContent className="p-6 text-xs text-[var(--ink-muted)]">
            No custom tenant policies persisted yet (YAML baseline <code className="font-mono">default_v1.yaml</code> applies).
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {policiesQ.data?.map((pol) => (
            <Card key={pol.version}>
              <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle className="font-mono">Policy v{pol.version}</CardTitle>
                  <CardDescription>
                    Hash: {shortId(pol.content_hash, 12, 6)} · Created {formatIstDateTime(pol.created_at, true)} by{" "}
                    {shortId(pol.created_by)}
                  </CardDescription>
                </div>
                <StatusBadge domain="policy" status={pol.status} />
              </CardHeader>
              <CardContent className="space-y-3">
                <pre className="max-h-48 overflow-auto rounded bg-[var(--bg-subtle)] p-3 font-mono text-[11px]">
                  {JSON.stringify(pol.content, null, 2)}
                </pre>
                {pol.simulation && (
                  <div className="rounded border border-sky-300 bg-sky-50/60 p-2.5 text-xs">
                    <strong>Simulation Result: </strong>
                    <span className="font-mono">{JSON.stringify(pol.simulation)}</span>
                  </div>
                )}
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setOpError(null);
                      setOpTarget({ version: pol.version, op: "simulate" });
                    }}
                  >
                    <Play className="h-3.5 w-3.5" />
                    Simulate
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setOpError(null);
                      setOpTarget({ version: pol.version, op: "shadow" });
                    }}
                  >
                    <Eye className="h-3.5 w-3.5" />
                    Shadow
                  </Button>
                  <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.ADMIN_POLICIES_APPROVE}>
                    <Button
                      size="sm"
                      variant="teal"
                      onClick={() => {
                        setOpError(null);
                        setOpTarget({ version: pol.version, op: "approve" });
                      }}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Approve
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => {
                        setOpError(null);
                        setOpTarget({ version: pol.version, op: "activate" });
                      }}
                    >
                      <ShieldCheck className="h-3.5 w-3.5" />
                      Activate
                    </Button>
                  </PermissionGate>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <ConfirmationDialog
        open={Boolean(opTarget)}
        onOpenChange={(open) => {
          if (!open) setOpTarget(null);
        }}
        title={`Confirm Policy Action: ${opTarget?.op.toUpperCase()}`}
        description={`Execute ${opTarget?.op} on policy version ${opTarget?.version}. Maker-checker separation is enforced by the backend.`}
        confirmLabel="Execute"
        loading={opMut.isPending}
        errorMessage={opError}
        onConfirm={async () => {
          if (!opTarget) return;
          await opMut.mutateAsync(opTarget);
        }}
      />
    </div>
  );
}
