"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowRight, Landmark, Network, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { EmptyState } from "@/components/shared/EmptyState";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import { AccountListOutSchema, type AccountListOut } from "@/types/api/contracts";

const PAGE_SIZE = 50;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default function AccountsPage() {
  const router = useRouter();
  const { me, apiClient } = useAuth();
  const [accountInput, setAccountInput] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  const canCases = hasPermission(me?.permissions, PERMISSIONS.CASES_READ);

  // Tenant-scoped account directory (`GET /v1/accounts`, cursor-paginated, cases:read).
  const accountsQ = useInfiniteQuery({
    queryKey: queryKeys.accounts({ scope: "directory", limit: PAGE_SIZE }),
    enabled: canCases,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      apiClient.get<AccountListOut>("/v1/accounts", {
        query: { limit: PAGE_SIZE, ...(pageParam ? { cursor: pageParam } : {}) },
        schema: AccountListOutSchema,
      }),
    getNextPageParam: (last) => (last.has_more && last.next_cursor ? last.next_cursor : null),
  });
  const accounts = accountsQ.data?.pages.flatMap((p) => p.items) ?? [];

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
        description="Access denied: your role does not include the cases:read permission required for the account directory and mule profiles."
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
            Query <code className="font-mono">GET /v1/accounts/&#123;account_id&#125;/mule-profile</code> directly by Account UUID, or browse your institution&apos;s account directory below.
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

      {accountsQ.error ? <ErrorState error={accountsQ.error} onRetry={() => void accountsQ.refetch()} /> : null}
      {accountsQ.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : accounts.length === 0 && !accountsQ.error ? (
        <EmptyState
          title="No accounts in your institution"
          description="The account directory for your tenant is empty. Enter an Account UUID above to inspect directly."
        />
      ) : (
        <section aria-label="Account directory" className="space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {accounts.map((acct) => (
              <Card key={acct.id}>
                <CardContent className="p-4 space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <Landmark className="h-4 w-4 text-[var(--brand-teal)] shrink-0" aria-hidden="true" />
                      <span className="font-mono text-xs font-semibold truncate">{shortId(acct.id)}</span>
                    </div>
                    <RiskBadge
                      score={acct.mule_score ?? null}
                      status={acct.mule_score == null ? "UNAVAILABLE" : "AVAILABLE"}
                      showScore
                    />
                  </div>
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
                    <dt className="text-[var(--ink-muted)]">IFSC</dt>
                    <dd className="font-mono">{acct.ifsc}</dd>
                    <dt className="text-[var(--ink-muted)]">Type</dt>
                    <dd>{acct.account_type}</dd>
                    <dt className="text-[var(--ink-muted)]">Balance</dt>
                    <dd className="tabular-nums">{formatPaiseToInr(acct.balance_paise)}</dd>
                    <dt className="text-[var(--ink-muted)]">Opened</dt>
                    <dd>{formatIstDateTime(acct.opened_at, true)}</dd>
                  </dl>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge domain="account" status={acct.status} />
                    {acct.top_reasons.slice(0, 2).map((r) => (
                      <span
                        key={r}
                        className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] font-mono"
                      >
                        {r}
                      </span>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button size="sm" variant="outline" asChild>
                      <Link href={`/dashboard/accounts/${acct.id}`}>
                        Mule Profile
                        <ArrowRight className="h-3 w-3" />
                      </Link>
                    </Button>
                    <Button size="sm" variant="ghost" asChild>
                      <Link href={`/dashboard/graph/${acct.id}`}>
                        <Network className="h-3.5 w-3.5" />
                        Graph
                      </Link>
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
          {accountsQ.hasNextPage && (
            <div className="flex justify-center">
              <Button
                variant="outline"
                size="sm"
                disabled={accountsQ.isFetchingNextPage}
                onClick={() => void accountsQ.fetchNextPage()}
              >
                {accountsQ.isFetchingNextPage ? "Loading…" : "Load more accounts"}
              </Button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
