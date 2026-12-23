"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  FileUp,
  Lock,
  Network,
  Send,
  ShieldCheck,
  ShieldX,
  UserPlus,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { InvestigatorPanel } from "@/components/ai/InvestigatorPanel";
import { AuditTimeline } from "@/components/shared/AuditTimeline";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { EvidenceReference } from "@/components/shared/EvidenceReference";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RiskBadge } from "@/components/shared/RiskBadge";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect, Textarea } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { describeDeadline, formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  CaseDetailOutSchema,
  CaseNoteOutSchema,
  CaseOutSchema,
  EvidenceBundleOutSchema,
  EvidenceFileOutSchema,
  EvidenceListOutSchema,
  HoldListOutSchema,
  MuleProfileOutSchema,
  type CaseDetailOut,
  type CaseNoteOut,
  type CaseOut,
  type EvidenceBundleOut,
  type EvidenceFileOut,
  type EvidenceListOut,
  type HoldListOut,
  type MuleProfileOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

export default function CaseDetailPage() {
  const params = useParams<{ caseId: string }>();
  const caseId = params.caseId;
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [noteBody, setNoteBody] = useState("");
  const [assigneeUuid, setAssigneeUuid] = useState("");
  const [closeStatus, setCloseStatus] = useState<"CLOSED_CONFIRMED" | "CLOSED_FALSE_POSITIVE" | "CLOSED_NO_ACTION">(
    "CLOSED_CONFIRMED",
  );
  const [closeOpen, setCloseOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);

  const canRead = hasPermission(me?.permissions, PERMISSIONS.CASES_READ);
  const canWriteCase = hasPermission(me?.permissions, PERMISSIONS.CASES_WRITE);
  const canScanEvidence = hasPermission(me?.permissions, PERMISSIONS.ADMIN_USERS);
  const canReadEvidence = hasPermission(me?.permissions, PERMISSIONS.INVESTIGATOR_READ_EVIDENCE);
  const canHolds = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);

  const caseQ = useQuery({
    queryKey: queryKeys.caseDetail(caseId),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<CaseDetailOut>(apiPath`/v1/cases/${caseId}`, { schema: CaseDetailOutSchema }),
  });

  const detail = caseQ.data;
  const subjectAccountId = detail?.case.subject_account_id;

  const muleQ = useQuery({
    queryKey: queryKeys.muleProfile(subjectAccountId ?? "none"),
    enabled: Boolean(subjectAccountId && canRead),
    queryFn: () =>
      apiClient.get<MuleProfileOut>(apiPath`/v1/accounts/${subjectAccountId}/mule-profile`, {
        schema: MuleProfileOutSchema,
      }),
  });

  const evidenceQ = useQuery({
    queryKey: queryKeys.evidenceBundle(caseId),
    enabled: canReadEvidence,
    queryFn: () =>
      apiClient.get<EvidenceBundleOut>(apiPath`/v1/investigator/cases/${caseId}/evidence-bundle`, {
        schema: EvidenceBundleOutSchema,
      }),
  });

  const holdsQ = useQuery({
    queryKey: queryKeys.holds({ scope: "case", caseId }),
    enabled: canHolds,
    queryFn: () =>
      apiClient.get<HoldListOut>("/v1/holds", { query: { limit: 50 }, schema: HoldListOutSchema }),
  });

  const filesQ = useQuery({
    queryKey: queryKeys.caseEvidence(caseId),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<EvidenceListOut>(apiPath`/v1/cases/${caseId}/evidence`, {
        schema: EvidenceListOutSchema,
      }),
  });

  const uploadEvidenceMut = useMutation({
    mutationFn: async (file: File) => {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch(apiPath`/api/proxy/v1/cases/${caseId}/evidence`, {
        method: "POST",
        headers: me?.tenant_code ? { "X-Prahari-Tenant": me.tenant_code } : undefined,
        body: formData,
        credentials: "same-origin",
      });
      if (!res.ok) {
        const errPayload = await res.json().catch(() => ({ detail: `Upload failed (${res.status})` }));
        throw new Error(String(errPayload.detail ?? `Upload failed (${res.status})`));
      }
      return EvidenceFileOutSchema.parse(await res.json());
    },
    onSuccess: async () => {
      setUploadFile(null);
      setEvidenceError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.caseEvidence(caseId) });
    },
    onError: (err) => setEvidenceError(formatApiErrorMessage(err)),
  });

  const scanVerdictMut = useMutation({
    mutationFn: ({ fileId, approved }: { fileId: string; approved: boolean }) =>
      apiClient.post<EvidenceFileOut>(
        apiPath`/v1/admin/evidence/${fileId}:scan-result`,
        {
          approved,
          reason: approved ? "Verified clean via analyst quarantine review" : "Rejected during review",
        },
        { schema: EvidenceFileOutSchema },
      ),
    onSuccess: async () => {
      setEvidenceError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.caseEvidence(caseId) });
    },
    onError: (err) => setEvidenceError(formatApiErrorMessage(err)),
  });

  const handleDownloadEvidence = async (evFile: EvidenceFileOut) => {
    setEvidenceError(null);
    const res = await fetch(apiPath`/api/proxy/v1/evidence/${evFile.id}/download`, {
      headers: me?.tenant_code ? { "X-Prahari-Tenant": me.tenant_code } : undefined,
      credentials: "same-origin",
    });
    if (!res.ok) {
      const errPayload = await res.json().catch(() => ({ detail: `Download denied (${res.status})` }));
      setEvidenceError(String(errPayload.detail ?? `Download failed (${res.status})`));
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = evFile.filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const addNoteMut = useMutation({
    mutationFn: () =>
      apiClient.post<CaseNoteOut>(
        apiPath`/v1/cases/${caseId}/notes`,
        { body: noteBody },
        { schema: CaseNoteOutSchema },
      ),
    onSuccess: async () => {
      setNoteBody("");
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.caseDetail(caseId) });
    },
    onError: (err) => setActionError(formatApiErrorMessage(err)),
  });

  const assignMut = useMutation({
    mutationFn: () =>
      apiClient.post<CaseOut>(
        apiPath`/v1/cases/${caseId}:assign`,
        {
          assignee_user_id: assigneeUuid.trim(),
          version: detail?.case.version ?? 1,
        },
        { schema: CaseOutSchema },
      ),
    onSuccess: async () => {
      setAssigneeUuid("");
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.caseDetail(caseId) });
    },
    onError: (err) => setActionError(formatApiErrorMessage(err)),
  });

  const closeMut = useMutation({
    mutationFn: (reason: string) =>
      apiClient.post<CaseOut>(
        apiPath`/v1/cases/${caseId}:close`,
        {
          status: closeStatus,
          reason,
          version: detail?.case.version ?? 1,
        },
        { schema: CaseOutSchema },
      ),
    onSuccess: async () => {
      setCloseOpen(false);
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.caseDetail(caseId) });
    },
    onError: (err) => setActionError(formatApiErrorMessage(err)),
  });

  if (!canRead) return <PageHeader title="Case Detail" description="Access denied: cases:read required." />;
  if (caseQ.isLoading) return <LoadingSkeleton rows={6} />;
  if (caseQ.error) return <ErrorState error={caseQ.error} onRetry={() => void caseQ.refetch()} />;
  if (!detail) return null;

  const c = detail.case;
  const deadline = describeDeadline(c.sla_due_at);
  const caseHolds = (holdsQ.data?.items ?? []).filter((h) => h.case_id === caseId);
  const isClosed = c.status.startsWith("CLOSED_");

  return (
    <div className="space-y-6">
      <PageHeader
        title={`${c.case_number} — ${c.kind.replaceAll("_", " ")}`}
        description={`Case UUID: ${c.id} · Version ${c.version} · Opened ${formatIstDateTime(c.opened_at, true)} · SLA: ${deadline.label}`}
        badges={
          <>
            <StatusBadge domain="case" status={c.status} />
            <span className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-mono">
              Priority P{c.priority}
            </span>
          </>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/investigations">
                <ArrowLeft className="h-3.5 w-3.5" />
                All Cases
              </Link>
            </Button>
            {c.subject_account_id && (
              <Button variant="outline" size="sm" asChild>
                <Link href={`/dashboard/graph/${c.subject_account_id}`}>
                  <Network className="h-3.5 w-3.5" />
                  Graph Explorer
                </Link>
              </Button>
            )}
            {!isClosed && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.CASES_WRITE}>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => {
                    setActionError(null);
                    setCloseOpen(true);
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Close Case
                </Button>
              </PermissionGate>
            )}
          </div>
        }
      />

      {actionError && <ErrorState title="Case operation failed" error={new Error(actionError)} />}

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="accounts">Accounts & Graph</TabsTrigger>
          <TabsTrigger value="evidence">Evidence</TabsTrigger>
          <TabsTrigger value="files">Evidence Files ({filesQ.data?.items.length ?? 0})</TabsTrigger>
          <TabsTrigger value="notes">Investigation Notes ({detail.notes.length})</TabsTrigger>
          <TabsTrigger value="holds">Holds ({caseHolds.length})</TabsTrigger>
          <TabsTrigger value="timeline">Activity History ({detail.timeline.length})</TabsTrigger>
          <TabsTrigger value="ai">AI Investigator</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <Card className="lg:col-span-7">
            <CardHeader>
              <CardTitle>Investigation Overview</CardTitle>
              <CardDescription>Linked alerts, assignment state, and SLA deadline tracking.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <dl className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <dt className="text-[var(--ink-muted)]">Institution</dt>
                  <dd className="font-mono font-semibold">{me?.tenant_code}</dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">Assignee User UUID</dt>
                  <dd className="font-mono">{c.assignee_user_id ?? "Unassigned"}</dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">Subject Account</dt>
                  <dd className="font-mono">
                    {c.subject_account_id ? (
                      <Link href={`/dashboard/accounts/${c.subject_account_id}`} className="text-[var(--brand-cyan)] hover:underline">
                        {c.subject_account_id}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--ink-muted)]">SLA Due</dt>
                  <dd className="tabular-nums">{formatIstDateTime(c.sla_due_at)}</dd>
                </div>
              </dl>

              {c.closure_reason && (
                <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-3 text-xs">
                  <span className="font-semibold">Closure Reason: </span>
                  {c.closure_reason}
                </div>
              )}

              <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                  Linked Alerts ({detail.alerts.length})
                </h3>
                {detail.alerts.length === 0 ? (
                  <p className="text-xs text-[var(--ink-muted)]">No alerts linked.</p>
                ) : (
                  detail.alerts.map((a) => (
                    <Link
                      key={a.id}
                      href={`/dashboard/alerts/${a.id}`}
                      className="flex items-center justify-between rounded border border-[var(--border-subtle)] p-2.5 text-xs hover:bg-[var(--bg-subtle)]"
                    >
                      <div>
                        <span className="font-semibold">{a.kind.replaceAll("_", " ")}</span>
                        <span className="ml-2 font-mono text-[var(--ink-muted)]">{shortId(a.id)}</span>
                      </div>
                      <RiskBadge band={a.severity} score={a.score} showScore />
                    </Link>
                  ))
                )}
              </div>
            </CardContent>
          </Card>

          <Card className="lg:col-span-5 h-fit">
            <CardHeader>
              <CardTitle>Case Assignment</CardTitle>
              <CardDescription>Optimistically locked assignment (version {c.version}).</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <PermissionGate
                grantedPermissions={me?.permissions}
                permission={PERMISSIONS.CASES_ASSIGN}
                fallback={
                  <p className="text-xs text-[var(--ink-muted)]">
                    Assignment requires <code className="font-mono">cases:assign</code> permission.
                  </p>
                }
              >
                <div className="space-y-1">
                  <Label htmlFor="assign-user-uuid">Assignee User UUID</Label>
                  <Input
                    id="assign-user-uuid"
                    value={assigneeUuid}
                    onChange={(e) => setAssigneeUuid(e.target.value)}
                    placeholder="Enter operator UUID..."
                    className="font-mono text-xs"
                  />
                </div>
                <Button
                  size="sm"
                  onClick={() => assignMut.mutate()}
                  disabled={assignMut.isPending || !assigneeUuid.trim()}
                >
                  <UserPlus className="h-3.5 w-3.5" />
                  {assignMut.isPending ? "Assigning..." : "Assign Case"}
                </Button>
              </PermissionGate>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="accounts">
          <Card>
            <CardHeader>
              <CardTitle>Linked Account Intelligence</CardTitle>
              <CardDescription>Mule risk profile and graph link for the case subject account.</CardDescription>
            </CardHeader>
            <CardContent>
              {!c.subject_account_id ? (
                <p className="text-xs text-[var(--ink-muted)]">No subject account attached to this case.</p>
              ) : muleQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : muleQ.error ? (
                <ErrorState error={muleQ.error} />
              ) : muleQ.data ? (
                <div className="space-y-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <RiskBadge score={muleQ.data.score} showScore />
                    <span className="font-mono text-[var(--ink-muted)]">Model: {muleQ.data.model}</span>
                  </div>
                  <p>
                    24h Credits: <strong>{muleQ.data.credits_24h_count}</strong> (
                    {formatPaiseToInr(muleQ.data.credits_24h_paise)}) · Distinct Payers:{" "}
                    <strong>{muleQ.data.distinct_payers_24h}</strong>
                  </p>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" asChild>
                      <Link href={`/dashboard/accounts/${muleQ.data.account_id}`}>Full Account Profile</Link>
                    </Button>
                    <Button size="sm" variant="teal" asChild>
                      <Link href={`/dashboard/graph/${muleQ.data.account_id}`}>Open Graph Explorer</Link>
                    </Button>
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="evidence">
          <Card>
            <CardHeader>
              <CardTitle>Canonical Case Evidence Bundle</CardTitle>
              <CardDescription>
                Read-only evidence items from <code className="font-mono">GET /v1/investigator/cases/&#123;id&#125;/evidence-bundle</code>.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {!canReadEvidence ? (
                <p className="text-xs text-[var(--ink-muted)]">
                  Requires <code className="font-mono">investigator:read_evidence</code> permission.
                </p>
              ) : evidenceQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : evidenceQ.error ? (
                <ErrorState error={evidenceQ.error} />
              ) : (evidenceQ.data?.items.length ?? 0) === 0 ? (
                <p className="text-xs text-[var(--ink-muted)]">No evidence has been collected in this bundle yet.</p>
              ) : (
                evidenceQ.data?.items.map((item) => (
                  <div key={item.evidence_id} className="rounded-md border border-[var(--border-subtle)] p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <EvidenceReference evidenceId={item.evidence_id} summary={item.summary} />
                      <span className="text-[11px] font-semibold uppercase text-[var(--ink-muted)]">{item.kind}</span>
                    </div>
                    <p className="text-xs text-[var(--ink-secondary)]">{item.summary}</p>
                    <pre className="overflow-x-auto rounded bg-[var(--bg-subtle)] p-2 font-mono text-[11px]">
                      {JSON.stringify(item.data, null, 2)}
                    </pre>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="files">
          <Card>
            <CardHeader>
              <CardTitle>Case Evidence Files (Quarantine & Scan Pipeline)</CardTitle>
              <CardDescription>
                Uploaded artifacts undergo magic-byte validation, SHA-256 hashing, and fail-closed quarantine before download.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {evidenceError && <ErrorState title="Evidence operation failed" error={new Error(evidenceError)} />}

              {canWriteCase && (
                <div className="flex flex-wrap items-end gap-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 p-3.5">
                  <div className="space-y-1 flex-1 min-w-[220px]">
                    <Label htmlFor="case-evidence-file">Attach Evidence File (.pdf, .png, .jpg, .txt)</Label>
                    <Input
                      id="case-evidence-file"
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,.txt,.csv"
                      onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
                    />
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="teal"
                    disabled={!uploadFile || uploadEvidenceMut.isPending}
                    onClick={() => {
                      if (uploadFile) uploadEvidenceMut.mutate(uploadFile);
                    }}
                  >
                    <FileUp className="h-3.5 w-3.5" />
                    {uploadEvidenceMut.isPending ? "Uploading..." : "Upload & Quarantine"}
                  </Button>
                </div>
              )}

              {filesQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : filesQ.error ? (
                <ErrorState error={filesQ.error} onRetry={() => void filesQ.refetch()} />
              ) : (filesQ.data?.items.length ?? 0) === 0 ? (
                <p className="text-xs text-[var(--ink-muted)]">No evidence attachments uploaded for this case yet.</p>
              ) : (
                <div className="space-y-2.5">
                  {(filesQ.data?.items ?? []).map((ev) => (
                    <div
                      key={ev.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[var(--border-subtle)] p-3 text-xs"
                    >
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold">{ev.filename}</span>
                          <span className="rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[11px]">
                            {ev.quarantine_status}
                          </span>
                        </div>
                        <p className="font-mono text-[11px] text-[var(--ink-muted)]">
                          {ev.detected_mime_type} · {ev.size_bytes} B · SHA-256: {ev.sha256_hex.slice(0, 16)}...
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        {canScanEvidence && ev.quarantine_status === "QUARANTINED" && (
                          <>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={scanVerdictMut.isPending}
                              onClick={() => scanVerdictMut.mutate({ fileId: ev.id, approved: true })}
                            >
                              <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                              Approve Clean
                            </Button>
                            <Button
                              size="sm"
                              variant="destructive"
                              disabled={scanVerdictMut.isPending}
                              onClick={() => scanVerdictMut.mutate({ fileId: ev.id, approved: false })}
                            >
                              <ShieldX className="h-3.5 w-3.5" />
                              Reject
                            </Button>
                          </>
                        )}
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={ev.quarantine_status !== "APPROVED"}
                          onClick={() => void handleDownloadEvidence(ev)}
                        >
                          <Download className="h-3.5 w-3.5" />
                          Download
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="notes" className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Investigation Notes (Append-Only)</CardTitle>
              <CardDescription>
                Submitted notes are immutable per Part 1 backend audit rules and cannot be edited or deleted.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.CASES_WRITE}>
                <div className="space-y-2">
                  <Label htmlFor="new-case-note">Add Investigation Note</Label>
                  <Textarea
                    id="new-case-note"
                    value={noteBody}
                    onChange={(e) => setNoteBody(e.target.value)}
                    placeholder="Record analyst findings, verification calls, or evidence context..."
                  />
                  <Button
                    size="sm"
                    onClick={() => addNoteMut.mutate()}
                    disabled={addNoteMut.isPending || !noteBody.trim()}
                  >
                    <Send className="h-3.5 w-3.5" />
                    {addNoteMut.isPending ? "Appending..." : "Append Note"}
                  </Button>
                </div>
              </PermissionGate>

              <div className="space-y-2.5 border-t border-[var(--border-subtle)] pt-4">
                {detail.notes.length === 0 ? (
                  <p className="text-xs text-[var(--ink-muted)]">No investigation notes recorded yet.</p>
                ) : (
                  detail.notes.map((n) => (
                    <div key={n.id} className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--ink-muted)]">
                        <span className="font-mono">Author: {shortId(n.author_user_id)}</span>
                        <span className="tabular-nums">{formatIstDateTime(n.created_at)}</span>
                      </div>
                      <p className="mt-1.5 whitespace-pre-wrap text-xs text-[var(--ink-primary)]">{n.body}</p>
                    </div>
                  ))
                )}
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="holds">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
                <CardTitle>Linked Temporary Debit Holds</CardTitle>
                <CardDescription>Simulated RBI Draft SOP holds associated with this case.</CardDescription>
              </div>
              {c.subject_account_id && (
                <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.HOLDS_PROPOSE}>
                  <Button size="sm" asChild>
                    <Link href={`/dashboard/holds?proposeAccount=${c.subject_account_id}&caseId=${c.id}`}>
                      <Lock className="h-3.5 w-3.5" />
                      Propose Hold
                    </Link>
                  </Button>
                </PermissionGate>
              )}
            </CardHeader>
            <CardContent className="space-y-2">
              {caseHolds.length === 0 ? (
                <p className="text-xs text-[var(--ink-muted)]">No holds linked to this case.</p>
              ) : (
                caseHolds.map((h) => (
                  <Link
                    key={h.id}
                    href={`/dashboard/holds/${h.id}`}
                    className="flex items-center justify-between rounded-md border border-[var(--border-subtle)] p-3 text-xs hover:bg-[var(--bg-subtle)]"
                  >
                    <div>
                      <span className="font-semibold">
                        {h.scope} Hold {h.amount_paise ? formatPaiseToInr(h.amount_paise) : ""}
                      </span>
                      <p className="font-mono text-[11px] text-[var(--ink-muted)]">{h.id}</p>
                    </div>
                    <StatusBadge domain="hold" status={h.state} />
                  </Link>
                ))
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="timeline">
          <Card>
            <CardHeader>
              <CardTitle>Case Activity History</CardTitle>
              <CardDescription>Chronological append-only audit trail of case events.</CardDescription>
            </CardHeader>
            <CardContent>
              <AuditTimeline
                items={detail.timeline.map((ev) => ({
                  id: ev.id,
                  title: ev.event,
                  timestamp: ev.at,
                  actor: `${ev.actor_type}:${ev.actor_id}`,
                  details: ev.details,
                }))}
              />
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="ai">
          <InvestigatorPanel caseId={c.id} caseNumber={c.case_number} />
        </TabsContent>
      </Tabs>

      <ConfirmationDialog
        open={closeOpen}
        onOpenChange={setCloseOpen}
        title="Close Investigation Case"
        description={`Select closure outcome for ${c.case_number} (optimistic lock version ${c.version}).`}
        confirmLabel="Confirm Close Case"
        variant="destructive"
        requireRemarks
        remarksMinLength={5}
        loading={closeMut.isPending}
        errorMessage={actionError}
        onConfirm={async (reason) => {
          await closeMut.mutateAsync(reason);
        }}
      >
        <div className="space-y-1">
          <Label htmlFor="close-status-select">Closure Status</Label>
          <NativeSelect
            id="close-status-select"
            value={closeStatus}
            onChange={(e) => setCloseStatus(e.target.value as typeof closeStatus)}
          >
            <option value="CLOSED_CONFIRMED">Closed — Confirmed Fraud / Mule</option>
            <option value="CLOSED_FALSE_POSITIVE">Closed — False Positive</option>
            <option value="CLOSED_NO_ACTION">Closed — No Action</option>
          </NativeSelect>
        </div>
      </ConfirmationDialog>
    </div>
  );
}
