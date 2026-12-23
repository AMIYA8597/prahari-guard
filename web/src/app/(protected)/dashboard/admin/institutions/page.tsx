"use client";

import { useQuery } from "@tanstack/react-query";
import { Building2 } from "lucide-react";
import { z } from "zod";
import { EmptyState, ErrorState } from "@/components/shared/EmptyState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { TenantSummaryOutSchema, type TenantSummaryOut } from "@/types/api/contracts";

const TenantSummaryListSchema = z.array(TenantSummaryOutSchema);

export default function AdminInstitutionsPage() {
  const { me, apiClient } = useAuth();
  const canView = hasPermission(me?.permissions, [PERMISSIONS.ADMIN_TENANTS, PERMISSIONS.ADMIN_USERS]);
  // The registry endpoint requires admin:users (all tenants for a platform admin, own tenant otherwise).
  const canListTenants = hasPermission(me?.permissions, PERMISSIONS.ADMIN_USERS);

  const tenantsQ = useQuery({
    queryKey: queryKeys.adminTenants(),
    enabled: canListTenants,
    queryFn: () =>
      apiClient.get<TenantSummaryOut[]>("/v1/admin/tenants", { schema: TenantSummaryListSchema }),
  });

  if (!canView) {
    return (
      <PageHeader
        title="Institutions"
        description="Access denied: requires admin:tenants or admin:users permission."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Institution Configuration"
        description="Active institution context and the tenant registry visible to your role."
      />

      <Card>
        <CardHeader>
          <div className="flex items-center gap-2">
            <Building2 className="h-4 w-4 text-[var(--brand-teal)]" />
            <CardTitle>Active Authenticated Institution</CardTitle>
          </div>
          <CardDescription>Verified via <code className="font-mono">GET /v1/me</code>.</CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
            <div>
              <dt className="text-[var(--ink-muted)]">Tenant Code</dt>
              <dd className="mt-0.5 font-mono text-sm font-semibold">{me?.tenant_code}</dd>
            </div>
            <div>
              <dt className="text-[var(--ink-muted)]">Tenant Kind</dt>
              <dd className="mt-0.5 font-mono text-sm">{me?.tenant_kind}</dd>
            </div>
            <div>
              <dt className="text-[var(--ink-muted)]">Tenant UUID</dt>
              <dd className="mt-0.5 font-mono text-xs">{me?.tenant_id}</dd>
            </div>
          </dl>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Institution Registry</CardTitle>
          <CardDescription>
            Tenants visible to you from <code className="font-mono">GET /v1/admin/tenants</code> (all tenants for a
            platform administrator, your own institution otherwise).
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          {!canListTenants ? (
            <p className="text-xs text-[var(--ink-muted)]">
              Listing institutions requires the <code className="font-mono">admin:users</code> permission.
            </p>
          ) : tenantsQ.isLoading ? (
            <LoadingSkeleton rows={3} />
          ) : tenantsQ.error ? (
            <ErrorState error={tenantsQ.error} onRetry={() => void tenantsQ.refetch()} />
          ) : (tenantsQ.data ?? []).length === 0 ? (
            <EmptyState title="No institutions" description="The registry returned no tenants for your scope." />
          ) : (
            <table className="w-full text-left text-xs" aria-label="Institution registry">
              <thead>
                <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                  <th className="py-2">Code</th>
                  <th className="py-2">Name</th>
                  <th className="py-2">Kind</th>
                  <th className="py-2">Bank Code</th>
                  <th className="py-2">Mode</th>
                  <th className="py-2">Tenant UUID</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {(tenantsQ.data ?? []).map((t) => (
                  <tr key={t.id}>
                    <td className="py-2 font-mono font-semibold">{t.code}</td>
                    <td className="py-2">{t.name}</td>
                    <td className="py-2 font-mono">{t.kind}</td>
                    <td className="py-2 font-mono">{t.bank_code ?? "—"}</td>
                    <td className="py-2">{t.demo_mode ? "Demo" : "Live"}</td>
                    <td className="py-2 font-mono text-[var(--ink-muted)]">{t.id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
