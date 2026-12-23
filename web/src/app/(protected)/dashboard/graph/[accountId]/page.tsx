"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Label, NativeSelect } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { AccountNeighbourhoodOutSchema, type AccountNeighbourhoodOut } from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

const GraphExplorerWorkspace = dynamic(
  () => import("@/components/graph/GraphExplorerWorkspace").then((m) => m.GraphExplorerWorkspace),
  { ssr: false, loading: () => <LoadingSkeleton rows={6} /> },
);

export default function GraphAccountPage() {
  const params = useParams<{ accountId: string }>();
  const accountId = params.accountId;
  const { me, apiClient } = useAuth();
  const [hops, setHops] = useState(2);

  const canGraph = hasPermission(me?.permissions, PERMISSIONS.GRAPH_READ);

  const graphQ = useQuery({
    queryKey: queryKeys.graphNeighbourhood(accountId, hops, null),
    enabled: canGraph,
    queryFn: () =>
      apiClient.get<AccountNeighbourhoodOut>(apiPath`/v1/graph/accounts/${accountId}/neighbourhood`, {
        query: { hops },
        schema: AccountNeighbourhoodOutSchema,
      }),
  });

  if (!canGraph) {
    return <PageHeader title="Graph Explorer" description="Access denied: graph:read permission required." />;
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={`Network Graph — ${shortId(accountId)}`}
        description="Bounded server-side transaction neighbourhood. Only observed transactions and authorised nodes are displayed."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-2">
              <Label htmlFor="graph-hops-select">Hops</Label>
              <NativeSelect
                id="graph-hops-select"
                value={String(hops)}
                onChange={(e) => setHops(Number(e.target.value))}
                className="h-8 w-24 text-xs"
              >
                <option value="1">1 hop</option>
                <option value="2">2 hops</option>
                <option value="3">3 hops</option>
              </NativeSelect>
            </div>
            <Button variant="outline" size="sm" asChild>
              <Link href={`/dashboard/accounts/${accountId}`}>
                <ArrowLeft className="h-3.5 w-3.5" />
                Account Profile
              </Link>
            </Button>
          </div>
        }
      />

      {graphQ.isLoading ? (
        <LoadingSkeleton rows={6} />
      ) : graphQ.error ? (
        <ErrorState error={graphQ.error} onRetry={() => void graphQ.refetch()} />
      ) : graphQ.data ? (
        <GraphExplorerWorkspace
          initialData={graphQ.data}
          onExpandNode={(targetAccountId) =>
            apiClient.get<AccountNeighbourhoodOut>(apiPath`/v1/graph/accounts/${targetAccountId}/neighbourhood`, {
              query: { hops: 1 },
              schema: AccountNeighbourhoodOutSchema,
            })
          }
        />
      ) : null}
    </div>
  );
}
