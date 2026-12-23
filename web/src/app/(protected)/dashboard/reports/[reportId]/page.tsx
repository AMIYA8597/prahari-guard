"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Download } from "lucide-react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth/auth-context";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { NcrpReportOutSchema, StrReportOutSchema, type NcrpReportOut, type StrReportOut } from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

function ReportDetailInner() {
  const params = useParams<{ reportId: string }>();
  const searchParams = useSearchParams();
  const kind = searchParams.get("kind") === "ncrp" ? "ncrp" : "str";
  const { apiClient } = useAuth();

  const reportQ = useQuery({
    queryKey: ["report-export", kind, params.reportId],
    queryFn: async () => {
      if (kind === "ncrp") {
        return apiClient.get<NcrpReportOut>(apiPath`/v1/reports/ncrp/${params.reportId}/export`, {
          schema: NcrpReportOutSchema,
        });
      }
      return apiClient.get<StrReportOut>(apiPath`/v1/reports/str/${params.reportId}/export`, {
        schema: StrReportOutSchema,
      });
    },
  });

  if (reportQ.isLoading) return <LoadingSkeleton rows={4} />;
  if (reportQ.error) return <ErrorState error={reportQ.error} />;
  const data = reportQ.data;
  if (!data) return null;

  const handleDownload = () => {
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `prahari-${kind}-${data.id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title={`${kind.toUpperCase()} Synthetic Report`}
        description={`Report ID: ${data.id} · Created ${formatIstDateTime(data.created_at)}`}
        badges={<StatusBadge domain="report" status={data.status} />}
        actions={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/reports">
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Reports
              </Link>
            </Button>
            <Button size="sm" onClick={handleDownload}>
              <Download className="h-3.5 w-3.5" />
              Download JSON
            </Button>
          </div>
        }
      />
      <Card>
        <CardHeader>
          <CardTitle>Synthetic Payload</CardTitle>
          <CardDescription>Authorised backend export payload.</CardDescription>
        </CardHeader>
        <CardContent>
          <pre className="overflow-x-auto rounded bg-[var(--bg-subtle)] p-4 font-mono text-xs">
            {JSON.stringify(data.payload, null, 2)}
          </pre>
        </CardContent>
      </Card>
    </div>
  );
}

export default function ReportDetailPage() {
  return (
    <Suspense fallback={<LoadingSkeleton rows={4} />}>
      <ReportDetailInner />
    </Suspense>
  );
}
