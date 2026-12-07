"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Building2 } from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { ClustersListOutSchema, type ClustersListOut } from "@/types/api/contracts";

export default function ConsortiumNetworksPage() {
  const { me, apiClient } = useAuth();
  const canOperate = hasPermission(me?.permissions, PERMISSIONS.CONSORTIUM_OPERATE);

  const clustersQ = useQuery({
    queryKey: ["consortium-networks-summary"],
    enabled: canOperate,
    queryFn: () =>
      apiClient.get<ClustersListOut>("/v1/consortium/clusters", {
        query: { limit: 50 },
        schema: ClustersListOutSchema,
      }),
  });

  if (!canOperate) {
    return (
      <PageHeader
        title="Consortium Network Comparison"
        description="Access denied: consortium:operate permission required."
      />
    );
  }

  const clusters = clustersQ.data?.items ?? [];
  const multiBankLinked = clusters.filter((c) => c.size > 1).length;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Single-Institution vs Simulated Consortium Visibility"
        description="Compares isolated bank visibility against pseudonymous multi-institution DSU cluster intelligence on synthetic datasets."
        actions={
          <Button variant="outline" size="sm" asChild>
            <Link href="/dashboard/consortium">
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Consortium Clusters
            </Link>
          </Button>
        }
      />

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Single-Institution Visibility (Isolated)</CardTitle>
            <CardDescription>What one bank observes using only local ledger & device history.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs text-[var(--ink-secondary)]">
            <p>• Sees only intra-bank transfers and local account age / dwell features.</p>
            <p>• External mule hops (`PRBB` → `PRBC`) appear only as isolated outbound credits.</p>
            <p>• Shared devices or revoked mobiles reported by peer banks remain invisible without consortium lookup.</p>
          </CardContent>
        </Card>

        <Card className="border-teal-300 dark:border-teal-800">
          <CardHeader>
            <div className="flex items-center gap-2 text-[var(--brand-teal)]">
              <Building2 className="h-4 w-4" />
              <CardTitle>Simulated Multi-Bank Consortium Visibility</CardTitle>
            </div>
            <CardDescription>Live hub cluster summary from <code className="font-mono">/v1/consortium/clusters</code>.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            <p>
              • Active clusters in hub page: <strong>{clusters.length}</strong> (
              <strong>{multiBankLinked}</strong> multi-member connected components).
            </p>
            <p>• Links identifiers across banks strictly via keyed HMAC-SHA256 pseudonymous <code className="font-mono">net_id</code>s.</p>
            <p>• Confirmed mule signals propagate into payer-side policy rules (`PAYEE_CONSORTIUM_CONFIRMED`) before settlement.</p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
