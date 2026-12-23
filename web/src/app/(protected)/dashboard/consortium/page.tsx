"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Building2, Network, Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { DataTable } from "@/components/shared/DataTable";
import { ErrorState } from "@/components/shared/ErrorState";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  ClusterDetailOutSchema,
  ClustersListOutSchema,
  type ClusterDetailOut,
  type ClusterSummaryOut,
  type ClustersListOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function ConsortiumPage() {
  const { me, apiClient } = useAuth();
  const [riskFilter, setRiskFilter] = useState("");
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(null);
  const [lookupNetId, setLookupNetId] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const [cursorStack, setCursorStack] = useState<string[]>([]);

  const canOperate = hasPermission(me?.permissions, PERMISSIONS.CONSORTIUM_OPERATE);
  const canLookup = hasPermission(me?.permissions, PERMISSIONS.CONSORTIUM_LOOKUP);

  const clustersQ = useQuery({
    queryKey: queryKeys.consortiumClusters({ riskFilter, cursor, limit: 50 }),
    enabled: canOperate,
    queryFn: () =>
      apiClient.get<ClustersListOut>("/v1/consortium/clusters", {
        query: { risk_level: riskFilter || undefined, limit: 50, cursor: cursor || undefined },
        schema: ClustersListOutSchema,
      }),
  });

  const detailQ = useQuery({
    queryKey: queryKeys.consortiumCluster(selectedClusterId ?? "none"),
    enabled: Boolean(selectedClusterId && canOperate),
    queryFn: () =>
      apiClient.get<ClusterDetailOut>(apiPath`/v1/consortium/clusters/${selectedClusterId}`, {
        schema: ClusterDetailOutSchema,
      }),
  });

  const lookupMut = useMutation({
    mutationFn: () =>
      apiClient.post<{
        items: Array<{
          net_id: string;
          risk_level: string | null;
          score: string | number | null;
          reporting_banks: number | null;
          cluster_id: string | null;
          revoked: boolean;
        }>;
      }>("/v1/consortium/lookup", { net_ids: [lookupNetId.trim().toLowerCase()] }),
  });

  const columns: ColumnDef<ClusterSummaryOut, unknown>[] = [
    {
      accessorKey: "cluster_id",
      header: "Cluster ID",
      cell: ({ row }) => (
        <button
          type="button"
          onClick={() => setSelectedClusterId(row.original.cluster_id)}
          className="font-mono text-xs font-semibold text-[var(--brand-cyan)] hover:underline cursor-pointer"
        >
          {shortId(row.original.cluster_id)}
        </button>
      ),
    },
    {
      accessorKey: "risk_level",
      header: "Cluster Risk",
      cell: ({ row }) => (
        <RiskBadge
          band={row.original.risk_level === "CONFIRMED_MULE" ? "CRITICAL" : row.original.risk_level === "SUSPECT" ? "HIGH" : "GUARDED"}
        />
      ),
    },
    {
      accessorKey: "size",
      header: "Pseudonymous Members",
      cell: ({ row }) => <span className="tabular-nums font-medium">{row.original.size}</span>,
    },
    {
      accessorKey: "confirmed_count",
      header: "Confirmed Signals",
      cell: ({ row }) => <span className="tabular-nums font-semibold">{row.original.confirmed_count}</span>,
    },
    {
      accessorKey: "computed_at",
      header: "Computed At",
      cell: ({ row }) => (
        <span className="text-xs tabular-nums text-[var(--ink-muted)]">
          {formatIstDateTime(row.original.computed_at, true)}
        </span>
      ),
    },
  ];

  if (!canOperate && !canLookup) {
    return (
      <PageHeader
        title="Consortium Intelligence"
        description="Access denied: requires consortium:operate or consortium:lookup permission."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Consortium Intelligence (Simulated Hub)"
        description="Pseudonymous cross-institution risk signals and DSU mule clusters. Displays only keyed SHA-256 net_id digests — never raw customer PII or mobile numbers."
        actions={
          canOperate ? (
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/consortium/networks">
                <Network className="h-3.5 w-3.5" />
                Single-Bank vs Consortium Comparison
              </Link>
            </Button>
          ) : undefined
        }
      />

      <div className="rounded-md border border-teal-300 bg-teal-50/70 px-4 py-2.5 text-xs text-teal-950 dark:border-teal-800 dark:bg-teal-950/50 dark:text-teal-200">
        <Building2 className="mr-1.5 inline h-3.5 w-3.5" aria-hidden="true" />
        <strong>Simulated Consortium Notice:</strong> All cross-institution clusters operate over synthetic banks (<code className="font-mono">PRBA</code>, <code className="font-mono">PRBB</code>, <code className="font-mono">PRBC</code>). Cryptographic keys and raw identifiers remain strictly server-side.
      </div>

      <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.CONSORTIUM_LOOKUP}>
        <Card>
          <CardHeader>
            <CardTitle>Pseudonymous Identifier Lookup</CardTitle>
            <CardDescription>
              Query <code className="font-mono">POST /v1/consortium/lookup</code> with a 64-character hex <code className="font-mono">net_id</code>.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                lookupMut.mutate();
              }}
              className="flex flex-col gap-3 sm:flex-row sm:items-end"
            >
              <div className="flex-1 space-y-1">
                <Label htmlFor="cons-net-id">Pseudonymous Net ID (64 hex chars)</Label>
                <Input
                  id="cons-net-id"
                  value={lookupNetId}
                  onChange={(e) => setLookupNetId(e.target.value)}
                  placeholder="64-character SHA-256 HMAC hex digest..."
                  className="font-mono text-xs"
                />
              </div>
              <Button type="submit" disabled={lookupMut.isPending || lookupNetId.trim().length !== 64}>
                <Search className="h-3.5 w-3.5" />
                Lookup Net ID
              </Button>
            </form>
            {lookupMut.error && <ErrorState error={lookupMut.error} />}
            {lookupMut.data && (
              <pre className="rounded bg-[var(--bg-subtle)] p-3 font-mono text-xs overflow-x-auto">
                {JSON.stringify(lookupMut.data.items, null, 2)}
              </pre>
            )}
          </CardContent>
        </Card>
      </PermissionGate>

      {canOperate && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-7">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">Detected DSU Network Clusters</h2>
              <NativeSelect
                aria-label="Filter cluster risk level"
                value={riskFilter}
                onChange={(e) => {
                  setRiskFilter(e.target.value);
                  setCursor(null);
                  setCursorStack([]);
                }}
                className="h-8 w-44 text-xs"
              >
                <option value="">All risk levels</option>
                <option value="CONFIRMED_MULE">CONFIRMED_MULE</option>
                <option value="SUSPECT">SUSPECT</option>
                <option value="WATCH">WATCH</option>
              </NativeSelect>
            </div>
            <DataTable
              data={clustersQ.data?.items ?? []}
              columns={columns}
              loading={clustersQ.isLoading}
              error={clustersQ.error}
              onRetry={() => void clustersQ.refetch()}
              emptyTitle="No consortium clusters recorded"
              emptyDescription="No cross-institution clusters match this risk level."
              onRowClick={(c) => setSelectedClusterId(c.cluster_id)}
              hasMore={Boolean(clustersQ.data?.has_more && clustersQ.data?.next_cursor)}
              hasPrevPage={cursorStack.length > 0}
              onNextPage={() => {
                if (clustersQ.data?.next_cursor) {
                  setCursorStack((p) => [...p, cursor ?? ""]);
                  setCursor(clustersQ.data.next_cursor);
                }
              }}
              onPrevPage={() => {
                const prev = [...cursorStack];
                const popped = prev.pop();
                setCursorStack(prev);
                setCursor(popped || null);
              }}
            />
          </div>

          <Card className="lg:col-span-5 h-fit">
            <CardHeader>
              <CardTitle>Cluster Members (Pseudonymous)</CardTitle>
              <CardDescription>
                {selectedClusterId ? `Cluster ${shortId(selectedClusterId)}` : "Select a cluster row to inspect members."}
              </CardDescription>
            </CardHeader>
            <CardContent>
              {!selectedClusterId ? (
                <p className="text-xs text-[var(--ink-muted)]">Select a cluster on the left.</p>
              ) : detailQ.isLoading ? (
                <p className="text-xs text-[var(--ink-muted)]">Loading members...</p>
              ) : detailQ.error ? (
                <ErrorState error={detailQ.error} />
              ) : detailQ.data ? (
                <div className="space-y-2.5 text-xs">
                  {detailQ.data.members.map((m) => (
                    <div key={m.net_id} className="rounded border border-[var(--border-subtle)] p-2.5 space-y-1">
                      <div className="flex justify-between font-mono">
                        <span>{m.id_type} · {shortId(m.net_id, 10, 6)}</span>
                        <span>Banks: {m.reporting_banks}</span>
                      </div>
                      <p className="text-[11px] text-[var(--ink-muted)]">
                        Risk: {m.risk_level} · Score: {String(m.score)} · Last signal {formatIstDateTime(m.last_signal_at, true)}
                      </p>
                    </div>
                  ))}
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
