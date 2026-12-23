"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileBarChart2, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { FiledReportsCard } from "@/components/reports/FiledReportsCard";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  NcrpReportOutSchema,
  SopBreachListOutSchema,
  SopMisOutSchema,
  StrReportOutSchema,
  type NcrpReportOut,
  type SopBreachListOut,
  type SopMisOut,
  type StrReportOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function ReportsPage() {
  const { me, apiClient } = useAuth();
  const [strCaseId, setStrCaseId] = useState("");
  const [strSummary, setStrSummary] = useState("");
  const [createdStr, setCreatedStr] = useState<StrReportOut | null>(null);

  const [ncrpHoldId, setNcrpHoldId] = useState("");
  const [ncrpAckRef, setNcrpAckRef] = useState("");
  const [createdNcrp, setCreatedNcrp] = useState<NcrpReportOut | null>(null);

  const queryClient = useQueryClient();
  const canReadReports = hasPermission(me?.permissions, PERMISSIONS.REPORTS_READ);
  const canStr = hasPermission(me?.permissions, PERMISSIONS.REPORTS_EXPORT_STR);
  const canNcrp = hasPermission(me?.permissions, PERMISSIONS.REPORTS_EXPORT_NCRP);

  const misQ = useQuery({
    queryKey: queryKeys.sopMis(),
    enabled: canReadReports,
    queryFn: () => apiClient.get<SopMisOut>("/v1/reports/sop-mis", { schema: SopMisOutSchema }),
  });

  const breachesQ = useQuery({
    queryKey: queryKeys.sopBreaches({ limit: 50 }),
    enabled: canReadReports,
    queryFn: () =>
      apiClient.get<SopBreachListOut>("/v1/reports/sop-breaches", {
        query: { limit: 50 },
        schema: SopBreachListOutSchema,
      }),
  });

  const createStrMut = useMutation({
    mutationFn: () =>
      apiClient.post<StrReportOut>(
        "/v1/reports/str",
        { case_id: strCaseId.trim(), summary: strSummary.trim() || null },
        { schema: StrReportOutSchema },
      ),
    onSuccess: (rep) => {
      setCreatedStr(rep);
      void queryClient.invalidateQueries({ queryKey: queryKeys.strReports({ limit: 50 }) });
    },
  });

  const approveStrMut = useMutation({
    mutationFn: (reportId: string) =>
      apiClient.post<StrReportOut>(apiPath`/v1/reports/str/${reportId}:approve`, {}, { schema: StrReportOutSchema }),
    onSuccess: (rep) => {
      setCreatedStr(rep);
      void queryClient.invalidateQueries({ queryKey: queryKeys.strReports({ limit: 50 }) });
    },
  });

  const createNcrpMut = useMutation({
    mutationFn: () =>
      apiClient.post<NcrpReportOut>(
        apiPath`/v1/reports/ncrp/${ncrpHoldId.trim()}`,
        ncrpAckRef.trim() ? { ack_ref: ncrpAckRef.trim() } : {},
        { schema: NcrpReportOutSchema },
      ),
    onSuccess: (rep) => {
      setCreatedNcrp(rep);
      void queryClient.invalidateQueries({ queryKey: queryKeys.ncrpReports({ limit: 50 }) });
    },
  });

  const downloadCsv = async (path: string, filename: string) => {
    const csvText = await apiClient.get<string>(path, { query: { format: "csv" }, responseType: "text" });
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!canReadReports && !canStr && !canNcrp) {
    return (
      <PageHeader
        title="Reports & Regulatory Exports"
        description="Access denied: requires reports:read, reports:export_str, or reports:export_ncrp permission."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Regulatory Reporting & Synthetic Exports"
        description="Backend-authorised SOP MIS reports, SOP breach audit CSV exports, and maker-checker synthetic STR/NCRP report workflows."
      />

      {canReadReports && (
        <div className="space-y-6">
          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <FileBarChart2 className="h-4 w-4 text-[var(--brand-teal)]" />
                  <CardTitle>Centralized SOP MIS Summary</CardTitle>
                </div>
                <CardDescription>
                  Institution: <code className="font-mono">{me?.tenant_code}</code> · Snapshot:{" "}
                  {misQ.data ? formatIstDateTime(misQ.data.as_of) : "—"} (Synthetic)
                </CardDescription>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void downloadCsv("/v1/reports/sop-mis", "prahari-sop-mis.csv")}
              >
                <Download className="h-3.5 w-3.5" />
                Export MIS CSV
              </Button>
            </CardHeader>
            <CardContent>
              {misQ.isLoading ? (
                <LoadingSkeleton rows={2} />
              ) : misQ.error ? (
                <ErrorState error={misQ.error} />
              ) : misQ.data ? (
                <dl className="grid grid-cols-2 gap-4 text-xs sm:grid-cols-4">
                  <div className="rounded border border-[var(--border-subtle)] p-3">
                    <dt className="text-[var(--ink-muted)]">Proposed / 2nd Approval</dt>
                    <dd className="mt-1 text-lg font-bold tabular-nums">
                      {misQ.data.proposed_count} / {misQ.data.pending_second_approval_count}
                    </dd>
                  </div>
                  <div className="rounded border border-[var(--border-subtle)] p-3">
                    <dt className="text-[var(--ink-muted)]">Active Amount Holds</dt>
                    <dd className="mt-1 text-lg font-bold tabular-nums">
                      {misQ.data.active_amount_holds_count} ({formatPaiseToInr(misQ.data.active_amount_held_paise, true)})
                    </dd>
                  </div>
                  <div className="rounded border border-[var(--border-subtle)] p-3">
                    <dt className="text-[var(--ink-muted)]">Continued / LEA Directed</dt>
                    <dd className="mt-1 text-lg font-bold tabular-nums">
                      {misQ.data.continued_reported_count} / {misQ.data.lea_directed_count}
                    </dd>
                  </div>
                  <div className="rounded border border-[var(--border-subtle)] p-3">
                    <dt className="text-[var(--ink-muted)]">Open SOP Breaches</dt>
                    <dd className="mt-1 text-lg font-bold tabular-nums text-red-700">
                      {misQ.data.open_breaches_count}
                    </dd>
                  </div>
                </dl>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>SOP Deadline Breaches</CardTitle>
                <CardDescription>Recorded compliance SLA breaches from <code className="font-mono">/v1/reports/sop-breaches</code>.</CardDescription>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void downloadCsv("/v1/reports/sop-breaches", "prahari-sop-breaches.csv")}
              >
                <Download className="h-3.5 w-3.5" />
                Export Breaches CSV
              </Button>
            </CardHeader>
            <CardContent>
              {breachesQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : breachesQ.error ? (
                <ErrorState error={breachesQ.error} />
              ) : (breachesQ.data?.items.length ?? 0) === 0 ? (
                <p className="text-xs text-[var(--ink-muted)]">No SOP breaches recorded.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-default)] text-[var(--ink-muted)]">
                        <th className="py-2">Kind</th>
                        <th className="py-2">Hold</th>
                        <th className="py-2">Due At</th>
                        <th className="py-2">Lag</th>
                        <th className="py-2">Resolved</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-subtle)]">
                      {breachesQ.data?.items.map((b) => (
                        <tr key={b.id}>
                          <td className="py-2 font-medium">{b.kind}</td>
                          <td className="py-2 font-mono">{b.hold_id ?? "—"}</td>
                          <td className="py-2 tabular-nums">{formatIstDateTime(b.due_at, true)}</td>
                          <td className="py-2 tabular-nums">{b.lag_seconds}s</td>
                          <td className="py-2 tabular-nums">
                            {b.resolved_at ? formatIstDateTime(b.resolved_at, true) : "Open"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {canReadReports && (
        <section aria-label="Filed reports" className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <FiledReportsCard kind="str" />
          <FiledReportsCard kind="ncrp" />
        </section>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.REPORTS_EXPORT_STR}>
          <Card>
            <CardHeader>
              <CardTitle>Synthetic STR Maker-Checker Export</CardTitle>
              <CardDescription>
                Create a DRAFT STR via <code className="font-mono">POST /v1/reports/str</code>, approve via a second compliance officer, and export.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="str-case-id">Case UUID</Label>
                <Input id="str-case-id" className="font-mono text-xs" value={strCaseId} onChange={(e) => setStrCaseId(e.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="str-summary">STR Summary (Optional)</Label>
                <Textarea id="str-summary" rows={2} value={strSummary} onChange={(e) => setStrSummary(e.target.value)} />
              </div>
              <Button size="sm" onClick={() => createStrMut.mutate()} disabled={createStrMut.isPending || !strCaseId.trim()}>
                <Plus className="h-3.5 w-3.5" />
                Create Synthetic STR Draft
              </Button>
              {createStrMut.error && <ErrorState error={createStrMut.error} />}
              {approveStrMut.error && <ErrorState error={approveStrMut.error} />}
              {createdStr && (
                <div className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 space-y-2 text-xs">
                  <div className="flex justify-between">
                    <span className="font-mono font-semibold">{createdStr.id}</span>
                    <StatusBadge domain="report" status={createdStr.status} />
                  </div>
                  <div className="flex gap-2">
                    {createdStr.status === "DRAFT" && (
                      <Button size="sm" variant="teal" onClick={() => approveStrMut.mutate(createdStr.id)}>
                        Approve STR (Checker)
                      </Button>
                    )}
                    <Button size="sm" variant="outline" asChild>
                      <Link href={`/dashboard/reports/${createdStr.id}?kind=str`}>Inspect / Export</Link>
                    </Button>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </PermissionGate>

        <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.REPORTS_EXPORT_NCRP}>
          <Card>
            <CardHeader>
              <CardTitle>Synthetic NCRP Report Export</CardTitle>
              <CardDescription>Generate and export an NCRP-style report for a hold via <code className="font-mono">POST /v1/reports/ncrp/&#123;hold_id&#125;</code>.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="space-y-1">
                <Label htmlFor="ncrp-hold-id">Hold UUID</Label>
                <Input id="ncrp-hold-id" className="font-mono text-xs" value={ncrpHoldId} onChange={(e) => setNcrpHoldId(e.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="ncrp-ack">NCRP Ack Reference (Optional)</Label>
                <Input id="ncrp-ack" value={ncrpAckRef} onChange={(e) => setNcrpAckRef(e.target.value)} />
              </div>
              <Button size="sm" onClick={() => createNcrpMut.mutate()} disabled={createNcrpMut.isPending || !ncrpHoldId.trim()}>
                <Plus className="h-3.5 w-3.5" />
                Create NCRP Report
              </Button>
              {createNcrpMut.error && <ErrorState error={createNcrpMut.error} />}
              {createdNcrp && (
                <div className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 space-y-2 text-xs">
                  <div className="flex justify-between">
                    <span className="font-mono font-semibold">{createdNcrp.id}</span>
                    <StatusBadge domain="report" status={createdNcrp.status} />
                  </div>
                  <Button size="sm" variant="outline" asChild>
                    <Link href={`/dashboard/reports/${createdNcrp.id}?kind=ncrp`}>Inspect / Export</Link>
                  </Button>
                </div>
              )}
            </CardContent>
          </Card>
        </PermissionGate>
      </div>
    </div>
  );
}
