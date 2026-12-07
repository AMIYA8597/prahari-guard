"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Landmark, Network, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { EmptyState } from "@/components/shared/EmptyState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  AlertListOutSchema,
  CaseListOutSchema,
  HoldListOutSchema,
  type AlertListOut,
  type CaseListOut,
  type HoldListOut,
} from "@/types/api/contracts";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function AccountsPage() {
  const router = useRouter();
  const { me, apiClient } = useAuth();
  const [accountInput, setAccountInput] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  const canCases = hasPermission(me?.permissions, PERMISSIONS.CASES_READ);
  const canAlerts = hasPermission(me?.permissions, PERMISSIONS.ALERTS_READ);
  const canHolds = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);

  const alertsQ = useQuery({
    queryKey: queryKeys.alerts({ scope: "accounts-dir", limit: 50 }),
    enabled: canAlerts,
    queryFn: () =>
      apiClient.get<AlertListOut>("/v1/alerts", { query: { limit: 50 }, schema: AlertListOutSchema }),
  });

  const casesQ = useQuery({
    queryKey: queryKeys.cases({ scope: "accounts-dir", limit: 50 }),
    enabled: canCases,
    queryFn: () =>
      apiClient.get<CaseListOut>("/v1/cases", { query: { limit: 50 }, schema: CaseListOutSchema }),
  });

  const holdsQ = useQuery({
    queryKey: queryKeys.holds({ scope: "accounts-dir", limit: 50 }),
    enabled: canHolds,
    queryFn: () =>
      apiClient.get<HoldListOut>("/v1/holds", { query: { limit: 50 }, schema: HoldListOutSchema }),
  });

  const discoveredAccounts = useMemo(() => {
    const map = new Map<
      string,
      {
        accountId: string;
        source: string;
        score: number | null;
        caseId: string | null;
        holdState: string | null;
      }
    >();

    for (const a of alertsQ.data?.items ?? []) {
      if (a.subject_account_id) {
        const existing = map.get(a.subject_account_id);
        map.set(a.subject_account_id, {
          accountId: a.subject_account_id,
          source: existing ? `${existing.source}, Alert` : `Alert (${a.kind})`,
          score: a.score ?? existing?.score ?? null,
          caseId: a.case_id ?? existing?.caseId ?? null,
          holdState: existing?.holdState ?? null,
        });
      }
    }
    for (const c of casesQ.data?.items ?? []) {
      if (c.subject_account_id) {
        const existing = map.get(c.subject_account_id);
        map.set(c.subject_account_id, {
          accountId: c.subject_account_id,
          source: existing ? `${existing.source}, Case` : `Case (${c.case_number})`,
          score: existing?.score ?? null,
          caseId: c.id,
          holdState: existing?.holdState ?? null,
        });
      }
    }
    for (const h of holdsQ.data?.items ?? []) {
      const existing = map.get(h.account_id);
      map.set(h.account_id, {
        accountId: h.account_id,
        source: existing ? `${existing.source}, Hold` : `Hold (${h.scope})`,
        score: existing?.score ?? null,
        caseId: h.case_id ?? existing?.caseId ?? null,
        holdState: h.state,
      });
    }

    return Array.from(map.values());
  }, [alertsQ.data, casesQ.data, holdsQ.data]);

  const handleLookup = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = accountInput.trim();
    if (!UUID_RE.test(trimmed)) {
      setLookupError("Enter a valid pseudonymous Account UUID.");
      return;
    }
    setLookupError(null);
    router.push(`/dashboard/accounts/${trimmed}`);
  };

  if (!canCases) {
    return (
      <PageHeader
        title="Account Intelligence"
        description="Access denied: your role does not include cases:read permission required for /v1/accounts/{id}/mule-profile."
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Account Intelligence & Mule Monitoring"
        description="Inspect pseudonymous account mule profiles, pass-through ratios, dwell metrics, and connected entities within your institution scope."
      />

      <Card>
        <CardHeader>
          <CardTitle>Lookup Pseudonymous Account</CardTitle>
          <CardDescription>
            Query <code className="font-mono">GET /v1/accounts/&#123;account_id&#125;/mule-profile</code> directly by Account UUID, or select an account surfaced from active alerts, cases, or holds below.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleLookup} className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1 space-y-1">
              <Label htmlFor="acct-uuid-input">Pseudonymous Account UUID</Label>
              <Input
                id="acct-uuid-input"
                value={accountInput}
                onChange={(e) => setAccountInput(e.target.value)}
                placeholder="e.g. 01938a2e-..."
                className="font-mono text-xs"
              />
              {lookupError && <p className="text-xs text-red-700">{lookupError}</p>}
            </div>
            <Button type="submit">
              <Search className="h-3.5 w-3.5" aria-hidden="true" />
              Open Account Profile
            </Button>
          </form>
        </CardContent>
      </Card>

      {alertsQ.isLoading || casesQ.isLoading || holdsQ.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : discoveredAccounts.length === 0 ? (
        <EmptyState
          title="No flagged accounts in recent queues"
          description="No subject accounts appeared in your recent alerts, cases, or holds. Enter an Account UUID above to inspect directly."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {discoveredAccounts.map((acct) => (
            <Card key={acct.accountId}>
              <CardContent className="p-4 space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <Landmark className="h-4 w-4 text-[var(--brand-teal)] shrink-0" aria-hidden="true" />
                    <span className="font-mono text-xs font-semibold truncate">{shortId(acct.accountId)}</span>
                  </div>
                  <RiskBadge
                    score={acct.score}
                    status={acct.score === null ? "UNAVAILABLE" : "AVAILABLE"}
                    showScore
                  />
                </div>
                <p className="text-xs text-[var(--ink-secondary)]">Surfaced via: {acct.source}</p>
                <div className="flex flex-wrap gap-2 pt-1">
                  <Button size="sm" variant="outline" asChild>
                    <Link href={`/dashboard/accounts/${acct.accountId}`}>
                      Mule Profile
                      <ArrowRight className="h-3 w-3" />
                    </Link>
                  </Button>
                  <Button size="sm" variant="ghost" asChild>
                    <Link href={`/dashboard/graph/${acct.accountId}`}>
                      <Network className="h-3.5 w-3.5" />
                      Graph
                    </Link>
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
