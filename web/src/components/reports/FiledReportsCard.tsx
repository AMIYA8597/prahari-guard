"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { EmptyState, ErrorState } from "@/components/shared/EmptyState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { shortId } from "@/lib/formatters/identifiers";
import { queryKeys } from "@/lib/query/query-keys";
import {
  NcrpReportListOutSchema,
  StrReportListOutSchema,
  type NcrpReportListOut,
  type StrReportListOut,
} from "@/types/api/contracts";

const LIMIT = 50;

type Row = { id: string; status: string; subjectLabel: string; subjectId: string; at: string };

/**
 * Latest STR or NCRP reports filed by this institution (`GET /v1/reports/str|ncrp`, reports:read).
 * Callers gate rendering on reports:read; the server enforces it again.
 */
export function FiledReportsCard({ kind }: { kind: "str" | "ncrp" }) {
  const { apiClient } = useAuth();

  const q = useQuery({
    queryKey: kind === "str" ? queryKeys.strReports({ limit: LIMIT }) : queryKeys.ncrpReports({ limit: LIMIT }),
    queryFn: async (): Promise<Row[]> => {
      if (kind === "str") {
        const res = await apiClient.get<StrReportListOut>("/v1/reports/str", {
          query: { limit: LIMIT },
          schema: StrReportListOutSchema,
        });
        return res.items.map((r) => ({
          id: r.id,
          status: r.status,
          subjectLabel: "Case",
          subjectId: r.case_id,
          at: r.filed_at ?? r.created_at,
        }));
      }
      const res = await apiClient.get<NcrpReportListOut>("/v1/reports/ncrp", {
        query: { limit: LIMIT },
        schema: NcrpReportListOutSchema,
      });
      return res.items.map((r) => ({
        id: r.id,
        status: r.status,
        subjectLabel: "Hold",
        subjectId: r.hold_id,
        at: r.submitted_at ?? r.created_at,
      }));
    },
  });

  const title = kind === "str" ? "STR Reports" : "NCRP Reports";
  const rows = q.data ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>
          Latest {LIMIT} for your institution (<code className="font-mono">GET /v1/reports/{kind}</code>).
        </CardDescription>
      </CardHeader>
      <CardContent>
        {q.error ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : null}
        {q.isLoading ? (
          <LoadingSkeleton rows={2} />
        ) : rows.length === 0 && !q.error ? (
          <EmptyState title={`No ${title}`} description="None have been created for your institution yet." />
        ) : (
          <ul aria-label={title} className="space-y-2">
            {rows.map((r) => (
              <li key={r.id}>
                <Link
                  href={`/dashboard/reports/${r.id}?kind=${kind}`}
                  className="flex items-center justify-between gap-3 rounded-md border border-[var(--border-subtle)] p-3 hover:bg-[var(--bg-subtle)]"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <StatusBadge domain="report" status={r.status} />
                      <span className="font-mono text-xs font-semibold">{shortId(r.id)}</span>
                    </div>
                    <p className="mt-1 text-[11px] text-[var(--ink-muted)]">
                      {r.subjectLabel} {shortId(r.subjectId)} · {formatIstDateTime(r.at, true)}
                    </p>
                  </div>
                  <ArrowRight className="h-4 w-4 shrink-0 text-[var(--ink-muted)]" aria-hidden="true" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
