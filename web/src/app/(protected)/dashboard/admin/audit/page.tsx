"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { ErrorState } from "@/components/shared/ErrorState";
import { FilterBar, SearchInput } from "@/components/shared/FilterBar";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  AuditListOutSchema,
  AuditVerifyOutSchema,
  type AuditListOut,
  type AuditVerifyOut,
} from "@/types/api/contracts";

export default function AdminAuditPage() {
  const { me, apiClient } = useAuth();
  const [entityType, setEntityType] = useState("");
  const [entityId, setEntityId] = useState("");
  const [search, setSearch] = useState("");

  const canAudit = hasPermission(me?.permissions, PERMISSIONS.AUDIT_READ);

  const auditQ = useQuery({
    queryKey: queryKeys.audit({ entityType, entityId }),
    enabled: canAudit,
    queryFn: () =>
      apiClient.get<AuditListOut>("/v1/audit", {
        query: {
          entity_type: entityType.trim() || undefined,
          entity_id: entityId.trim() || undefined,
          limit: 100,
        },
        schema: AuditListOutSchema,
      }),
  });

  const verifyMut = useMutation({
    mutationFn: () => apiClient.post<AuditVerifyOut>("/v1/audit:verify", {}, { schema: AuditVerifyOutSchema }),
  });

  if (!canAudit) {
    return (
      <PageHeader
        title="Audit Log Viewer"
        description="Access denied: audit:read permission is required."
      />
    );
  }

  const qLower = search.trim().toLowerCase();
  const rows = (auditQ.data?.items ?? []).filter((r) => {
    if (!qLower) return true;
    return `${r.seq} ${r.action} ${r.entity_type} ${r.entity_id} ${r.actor_id}`.toLowerCase().includes(qLower);
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Immutable Audit Log Viewer"
        description="Read-only SHA-256 hash-chained audit trail (prahari.audit_log). Records cannot be modified or deleted."
        actions={
          <Button variant="teal" size="sm" onClick={() => verifyMut.mutate()} disabled={verifyMut.isPending}>
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            {verifyMut.isPending ? "Verifying Chain..." : "Verify SHA-256 Hash Chain"}
          </Button>
        }
      />

      {verifyMut.error && <ErrorState error={verifyMut.error} />}
      {verifyMut.data && (
        <div
          role="status"
          className={`flex items-center gap-2 rounded-md border px-4 py-2.5 text-xs font-medium ${
            verifyMut.data.ok
              ? "border-emerald-300 bg-emerald-50 text-emerald-950"
              : "border-red-300 bg-red-50 text-red-950"
          }`}
        >
          {verifyMut.data.ok ? (
            <CheckCircle2 className="h-4 w-4 text-emerald-700 shrink-0" />
          ) : (
            <ShieldAlert className="h-4 w-4 text-red-700 shrink-0" />
          )}
          <span>
            Hash Chain Verification: {verifyMut.data.ok ? "INTACT" : "BROKEN"} · Checked {verifyMut.data.checked_count}{" "}
            entries
            {verifyMut.data.broken_at_seq !== null && verifyMut.data.broken_at_seq !== undefined
              ? ` · Broken at seq ${verifyMut.data.broken_at_seq} (${verifyMut.data.reason ?? ""})`
              : ""}
          </span>
        </div>
      )}

      <FilterBar
        hasActiveFilters={Boolean(entityType || entityId || search)}
        onReset={() => {
          setEntityType("");
          setEntityId("");
          setSearch("");
        }}
      >
        <SearchInput value={search} onChange={setSearch} placeholder="Filter loaded events by action, actor..." label="Search audit logs" />
        <div className="space-y-1">
          <Label htmlFor="audit-entity-type">Entity Type</Label>
          <Input
            id="audit-entity-type"
            value={entityType}
            onChange={(e) => setEntityType(e.target.value)}
            placeholder="e.g. hold, case, payment"
            className="w-40"
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-entity-id">Entity ID</Label>
          <Input
            id="audit-entity-id"
            value={entityId}
            onChange={(e) => setEntityId(e.target.value)}
            placeholder="UUID..."
            className="w-48 font-mono text-xs"
          />
        </div>
      </FilterBar>

      {auditQ.isLoading ? (
        <LoadingSkeleton rows={6} />
      ) : auditQ.error ? (
        <ErrorState error={auditQ.error} onRetry={() => void auditQ.refetch()} />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)]">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-[var(--border-default)] bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
              <tr>
                <th className="px-4 py-3">Seq</th>
                <th className="px-4 py-3">Timestamp (IST)</th>
                <th className="px-4 py-3">Actor</th>
                <th className="px-4 py-3">Action</th>
                <th className="px-4 py-3">Resource</th>
                <th className="px-4 py-3">Hash</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]">
              {rows.map((r) => (
                <tr key={r.seq} className="hover:bg-[var(--bg-subtle)]/50">
                  <td className="px-4 py-2.5 font-mono tabular-nums">#{r.seq}</td>
                  <td className="px-4 py-2.5 tabular-nums whitespace-nowrap">{formatIstDateTime(r.occurred_at, true)}</td>
                  <td className="px-4 py-2.5 font-mono">
                    {r.actor_type}:{shortId(r.actor_id, 10, 4)}
                  </td>
                  <td className="px-4 py-2.5 font-semibold">{r.action}</td>
                  <td className="px-4 py-2.5 font-mono">
                    {r.entity_type}:{shortId(r.entity_id)}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-[var(--ink-muted)]">{shortId(r.hash, 10, 6)}</td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-[var(--ink-muted)]">
                    No audit entries matched.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
