"use client";

import { Network, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { PageHeader } from "@/components/shared/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function GraphLandingPage() {
  const router = useRouter();
  const { me } = useAuth();
  const [accountId, setAccountId] = useState("");
  const [err, setErr] = useState<string | null>(null);

  if (!hasPermission(me?.permissions, PERMISSIONS.GRAPH_READ)) {
    return (
      <PageHeader
        title="Graph Explorer"
        description="Access denied: graph:read permission is required."
      />
    );
  }

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = accountId.trim();
    if (!UUID_RE.test(trimmed)) {
      setErr("Enter a valid pseudonymous Account UUID.");
      return;
    }
    setErr(null);
    router.push(`/dashboard/graph/${trimmed}`);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Graph Explorer"
        description="Explore bounded multi-hop transaction neighbourhoods using Cytoscape.js with server-side tenant scope enforcement."
      />
      <Card className="max-w-xl">
        <CardHeader>
          <div className="flex items-center gap-2 text-[var(--brand-teal)]">
            <Network className="h-5 w-5" aria-hidden="true" />
            <CardTitle>Open Account Neighbourhood</CardTitle>
          </div>
          <CardDescription>
            Enter an Account UUID to load its 1–3 hop transaction network from{" "}
            <code className="font-mono">GET /v1/graph/accounts/&#123;account_id&#125;/neighbourhood</code>.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={onSubmit} className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="graph-root-acct">Root Account UUID</Label>
              <Input
                id="graph-root-acct"
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                placeholder="01938a2e-..."
                className="font-mono text-xs"
              />
              {err && <p className="text-xs text-red-700">{err}</p>}
            </div>
            <Button type="submit">
              <Search className="h-3.5 w-3.5" />
              Load Neighbourhood
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
