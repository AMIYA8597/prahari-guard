"use client";

import { Building2 } from "lucide-react";
import { PageHeader } from "@/components/shared/PageHeader";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";

const SYNTHETIC_DIRECTORY = [
  { code: "PRBA", name: "Pragati Rashtriya Bank (Synthetic)", kind: "BANK", id: "01930000-0000-7000-8000-000000000011" },
  { code: "PRBB", name: "Prabhat Bharatiya Bank (Synthetic)", kind: "BANK", id: "01930000-0000-7000-8000-000000000012" },
  { code: "PRBC", name: "Pravah Cooperative Bank (Synthetic)", kind: "BANK", id: "01930000-0000-7000-8000-000000000013" },
  { code: "PRHUB", name: "Prahari Consortium Hub", kind: "CONSORTIUM_HUB", id: "01930000-0000-7000-8000-000000000002" },
  { code: "PLATFORM", name: "Prahari Platform Operator", kind: "PLATFORM", id: "01930000-0000-7000-8000-000000000001" },
];

export default function AdminInstitutionsPage() {
  const { me } = useAuth();
  const canView = hasPermission(me?.permissions, [PERMISSIONS.ADMIN_TENANTS, PERMISSIONS.ADMIN_USERS]);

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
        description="Active institution context and seeded synthetic banking tenants (supabase/seed.sql)."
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
          <CardTitle>Synthetic Seeded Institution Reference</CardTitle>
          <CardDescription>
            Standard synthetic institutions defined in <code className="font-mono">supabase/seed.sql</code> (fictional bank codes only).
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                <th className="py-2">Code</th>
                <th className="py-2">Synthetic Institution Name</th>
                <th className="py-2">Kind</th>
                <th className="py-2">Deterministic Seed UUID</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]">
              {SYNTHETIC_DIRECTORY.map((t) => (
                <tr key={t.code}>
                  <td className="py-2 font-mono font-semibold">{t.code}</td>
                  <td className="py-2">{t.name}</td>
                  <td className="py-2 font-mono">{t.kind}</td>
                  <td className="py-2 font-mono text-[var(--ink-muted)]">{t.id}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}
