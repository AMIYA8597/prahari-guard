"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, Clock, FileText, Gavel, ShieldCheck, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { AuditTimeline } from "@/components/shared/AuditTimeline";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { PageHeader } from "@/components/shared/PageHeader";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { describeDeadline, formatIstDateTime } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { shortId } from "@/lib/formatters/identifiers";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  HoldEventOutSchema,
  HoldOutSchema,
  type HoldEventOut,
  type HoldOut,
} from "@/types/api/contracts";
import { z } from "zod";
import { apiPath } from "@/lib/api/path";

export default function HoldDetailPage() {
  const params = useParams<{ holdId: string }>();
  const holdId = params.holdId;
  const queryClient = useQueryClient();
  const { me, apiClient } = useAuth();

  const [dialogMode, setDialogMode] = useState<
    "approve" | "second-approve" | "reject" | "decide" | null
  >(null);
  const [decideChoice, setDecideChoice] = useState<"REMOVE" | "CONTINUE_AND_REPORT" | "COMPLY_LEA">("REMOVE");
  const [releasedGenuine, setReleasedGenuine] = useState(false);
  const [ncrpAckRef, setNcrpAckRef] = useState("");
  const [modalError, setModalError] = useState<string | null>(null);

  const [expChannel, setExpChannel] = useState<"BRANCH" | "EMAIL" | "IN_APP" | "LETTER">("IN_APP");
  const [expText, setExpText] = useState("");
  const [leaAuthority, setLeaAuthority] = useState("");
  const [leaRef, setLeaRef] = useState("");
  const [leaInstr, setLeaInstr] = useState<"CONTINUE_HOLD" | "RELEASE" | "HOLD_ACCOUNT">("CONTINUE_HOLD");

  const canRead = hasPermission(me?.permissions, PERMISSIONS.HOLDS_READ);

  const holdQ = useQuery({
    queryKey: queryKeys.hold(holdId),
    enabled: canRead,
    queryFn: () => apiClient.get<HoldOut>(apiPath`/v1/holds/${holdId}`, { schema: HoldOutSchema }),
  });

  const timelineQ = useQuery({
    queryKey: queryKeys.holdTimeline(holdId),
    enabled: canRead,
    queryFn: () =>
      apiClient.get<HoldEventOut[]>(apiPath`/v1/holds/${holdId}/timeline`, {
        schema: z.array(HoldEventOutSchema),
      }),
  });

  const hold = holdQ.data;

  const refreshHold = async () => {
    await queryClient.invalidateQueries({ queryKey: queryKeys.hold(holdId) });
    await queryClient.invalidateQueries({ queryKey: queryKeys.holdTimeline(holdId) });
    await queryClient.invalidateQueries({ queryKey: ["holds"] });
  };

  const actionMut = useMutation({
    mutationFn: async (remarks: string) => {
      if (!hold || !dialogMode) throw new Error("Hold unavailable");
      if (dialogMode === "approve") {
        return apiClient.post<HoldOut>(apiPath`/v1/holds/${holdId}:approve`, { version: hold.version }, { schema: HoldOutSchema });
      }
      if (dialogMode === "second-approve") {
        return apiClient.post<HoldOut>(
          apiPath`/v1/holds/${holdId}:second-approve`,
          { version: hold.version },
          { schema: HoldOutSchema },
        );
      }
      if (dialogMode === "reject") {
        return apiClient.post<HoldOut>(
          apiPath`/v1/holds/${holdId}:reject`,
          { reason: remarks, version: hold.version },
          { schema: HoldOutSchema },
        );
      }
      return apiClient.post<HoldOut>(
        apiPath`/v1/holds/${holdId}:decide`,
        {
          decision: decideChoice,
          reason: remarks,
          version: hold.version,
          released_genuine: decideChoice === "REMOVE" ? releasedGenuine : false,
          ncrp_ack_ref: ncrpAckRef.trim() || null,
        },
        { schema: HoldOutSchema },
      );
    },
    onSuccess: async () => {
      setDialogMode(null);
      setModalError(null);
      await refreshHold();
    },
    onError: (err) => setModalError(formatApiErrorMessage(err)),
  });

  const explanationMut = useMutation({
    mutationFn: () =>
      apiClient.post(apiPath`/v1/holds/${holdId}/explanations`, {
        channel: expChannel,
        text: expText,
        document_refs: [],
      }),
    onSuccess: async () => {
      setExpText("");
      await refreshHold();
    },
  });

  const leaMut = useMutation({
    mutationFn: () =>
      apiClient.post(apiPath`/v1/holds/${holdId}/lea-instructions`, {
        authority: leaAuthority,
        reference_no: leaRef,
        instruction: leaInstr,
      }),
    onSuccess: async () => {
      setLeaAuthority("");
      setLeaRef("");
      await refreshHold();
    },
  });

  if (!canRead) return <PageHeader title="Hold Detail" description="Access denied: holds:read required." />;
  if (holdQ.isLoading) return <LoadingSkeleton rows={6} />;
  if (holdQ.error) return <ErrorState error={holdQ.error} onRetry={() => void holdQ.refetch()} />;
  if (!hold) return null;

  const nextDl = describeDeadline(hold.next_deadline_at);
  const canActActive =
    hold.state === "ACTIVE_AWAITING_EXPLANATION" ||
    hold.state === "UNDER_REVIEW" ||
    hold.state === "CONTINUED_REPORTED";

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Hold ${shortId(hold.id)} — ${hold.scope}`}
        description={`SOP Version: ${hold.sop_version} · Version ${hold.version} · Account ${shortId(hold.account_id)} · Basis: ${hold.basis.replaceAll("_", " ")}`}
        badges={<StatusBadge domain="hold" status={hold.state} />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link href="/dashboard/holds">
                <ArrowLeft className="h-3.5 w-3.5" />
                All Holds
              </Link>
            </Button>
            {hold.state === "PROPOSED" && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.HOLDS_APPROVE}>
                <Button
                  variant="teal"
                  size="sm"
                  onClick={() => {
                    setModalError(null);
                    setDialogMode("approve");
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Approve Hold
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => {
                    setModalError(null);
                    setDialogMode("reject");
                  }}
                >
                  <XCircle className="h-3.5 w-3.5" />
                  Reject Proposal
                </Button>
              </PermissionGate>
            )}
            {hold.state === "PENDING_SECOND_APPROVAL" && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.HOLDS_APPROVE}>
                <Button
                  variant="teal"
                  size="sm"
                  onClick={() => {
                    setModalError(null);
                    setDialogMode("second-approve");
                  }}
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Second Approve (Account Scope)
                </Button>
              </PermissionGate>
            )}
            {canActActive && (
              <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.HOLDS_DECIDE}>
                <Button
                  size="sm"
                  onClick={() => {
                    setModalError(null);
                    setDialogMode("decide");
                  }}
                >
                  <Gavel className="h-3.5 w-3.5" />
                  Record SOP Decision
                </Button>
              </PermissionGate>
            )}
          </div>
        }
      />

      <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Effective Hold Amount</p>
            <p className="mt-1 text-xl font-bold tabular-nums">
              {hold.effective_amount_paise
                ? formatPaiseToInr(hold.effective_amount_paise)
                : hold.scope === "ACCOUNT"
                  ? "Full Account Scope"
                  : "—"}
            </p>
            <p className="mt-1 text-[11px] text-[var(--ink-muted)]">Proposed by: {hold.proposed_by}</p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Next Backend SOP Deadline</p>
            <p className={`mt-1 flex items-center gap-1.5 text-sm font-semibold tabular-nums ${nextDl.overdue ? "text-red-700 dark:text-red-400" : ""}`}>
              <Clock className="h-4 w-4 shrink-0" aria-hidden="true" />
              {hold.next_deadline_at ? `${nextDl.label}` : "No pending deadline"}
            </p>
            <p className="mt-1 text-[11px] text-[var(--ink-muted)]">
              Kind: {hold.next_deadline_kind ?? "—"} · {formatIstDateTime(hold.next_deadline_at, true)}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-xs text-[var(--ink-muted)]">Maker-Checker Approvals</p>
            <p className="mt-1 text-xs font-mono">1st: {hold.approved_by ? shortId(hold.approved_by) : "Pending"}</p>
            <p className="mt-0.5 text-xs font-mono">
              2nd: {hold.scope === "ACCOUNT" ? (hold.second_approved_by ? shortId(hold.second_approved_by) : "Required") : "Not required (AMOUNT)"}
            </p>
          </CardContent>
        </Card>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>SOP Deadlines & Hold Metadata</CardTitle>
            <CardDescription>All dates originate from backend SOP configuration (<code className="font-mono">{hold.sop_version}</code>).</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            <dl className="grid grid-cols-2 gap-3">
              <div>
                <dt className="text-[var(--ink-muted)]">Account Reference</dt>
                <dd className="font-mono">
                  <Link href={`/dashboard/accounts/${hold.account_id}`} className="text-[var(--brand-cyan)] hover:underline">
                    {hold.account_id}
                  </Link>
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Linked Case</dt>
                <dd className="font-mono">
                  {hold.case_id ? (
                    <Link href={`/dashboard/investigations/${hold.case_id}`} className="text-[var(--brand-cyan)] hover:underline">
                      {shortId(hold.case_id)}
                    </Link>
                  ) : (
                    "—"
                  )}
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Notice Due / Sent</dt>
                <dd className="tabular-nums">
                  {formatIstDateTime(hold.notify_due_at, true)} / {formatIstDateTime(hold.notified_at, true)}
                </dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Explanation Due</dt>
                <dd className="tabular-nums">{formatIstDateTime(hold.explanation_due_at, true)}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Decision Due</dt>
                <dd className="tabular-nums">{formatIstDateTime(hold.decision_due_at, true)}</dd>
              </div>
              <div>
                <dt className="text-[var(--ink-muted)]">Auto-Release / Max Expiry</dt>
                <dd className="tabular-nums">
                  {formatIstDateTime(hold.auto_release_at, true)} / {formatIstDateTime(hold.max_expiry_at, true)}
                </dd>
              </div>
            </dl>

            <div className="border-t border-[var(--border-subtle)] pt-3">
              <p className="font-semibold text-[var(--ink-muted)]">Reason Codes & Justification</p>
              <p className="mt-1 font-mono">{hold.reason_codes.join(", ")}</p>
              {hold.justification && <p className="mt-1 text-[var(--ink-secondary)]">{hold.justification}</p>}
            </div>

            {hold.notices.length > 0 && (
              <div className="border-t border-[var(--border-subtle)] pt-3 space-y-2">
                <p className="font-semibold text-[var(--ink-muted)]">Generated Notices ({hold.notices.length})</p>
                {hold.notices.map((n) => (
                  <div key={n.id} className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 p-2.5">
                    <div className="flex justify-between font-mono text-[11px]">
                      <span>{n.template_id} ({n.language} · {n.channel})</span>
                      <span>{n.delivery_status}</span>
                    </div>
                    <p className="mt-1 text-xs">{n.body}</p>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <div className="space-y-6 lg:col-span-6">
          <PermissionGate grantedPermissions={me?.permissions} permission={PERMISSIONS.HOLDS_RECORD}>
            <Card>
              <CardHeader>
                <CardTitle>Customer Explanation & LEA Intake</CardTitle>
                <CardDescription>Record branch/app explanation or law-enforcement instructions.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-5">
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    explanationMut.mutate();
                  }}
                  className="space-y-2.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <Label htmlFor="exp-text">Record Customer Explanation</Label>
                    <NativeSelect
                      aria-label="Explanation channel"
                      value={expChannel}
                      onChange={(e) => setExpChannel(e.target.value as typeof expChannel)}
                      className="h-8 w-32 text-xs"
                    >
                      <option value="IN_APP">IN_APP</option>
                      <option value="EMAIL">EMAIL</option>
                      <option value="BRANCH">BRANCH</option>
                      <option value="LETTER">LETTER</option>
                    </NativeSelect>
                  </div>
                  <Textarea
                    id="exp-text"
                    rows={2}
                    value={expText}
                    onChange={(e) => setExpText(e.target.value)}
                    placeholder="Summarize explanation provided by account holder..."
                  />
                  {explanationMut.error && <ErrorState error={explanationMut.error} />}
                  <Button type="submit" size="sm" disabled={explanationMut.isPending || expText.trim().length < 3}>
                    <FileText className="h-3.5 w-3.5" />
                    Record Explanation
                  </Button>
                </form>

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    leaMut.mutate();
                  }}
                  className="space-y-2.5 border-t border-[var(--border-subtle)] pt-4"
                >
                  <p className="text-xs font-semibold">Record LEA Instruction</p>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <Input
                      aria-label="LEA Authority"
                      placeholder="Authority (e.g. Cyber Cell)"
                      value={leaAuthority}
                      onChange={(e) => setLeaAuthority(e.target.value)}
                    />
                    <Input
                      aria-label="LEA Reference Number"
                      placeholder="Ref No."
                      value={leaRef}
                      onChange={(e) => setLeaRef(e.target.value)}
                    />
                    <NativeSelect
                      aria-label="LEA Instruction Type"
                      value={leaInstr}
                      onChange={(e) => setLeaInstr(e.target.value as typeof leaInstr)}
                    >
                      <option value="CONTINUE_HOLD">CONTINUE_HOLD</option>
                      <option value="HOLD_ACCOUNT">HOLD_ACCOUNT</option>
                      <option value="RELEASE">RELEASE</option>
                    </NativeSelect>
                  </div>
                  {leaMut.error && <ErrorState error={leaMut.error} />}
                  <Button
                    type="submit"
                    size="sm"
                    variant="outline"
                    disabled={leaMut.isPending || leaAuthority.trim().length < 2 || leaRef.trim().length < 2}
                  >
                    Record LEA Instruction
                  </Button>
                </form>
              </CardContent>
            </Card>
          </PermissionGate>

          <Card>
            <CardHeader>
              <CardTitle>Hold Audit Timeline</CardTitle>
              <CardDescription>Immutable hold state transitions (<code className="font-mono">prahari.hold_events</code>).</CardDescription>
            </CardHeader>
            <CardContent>
              {timelineQ.isLoading ? (
                <LoadingSkeleton rows={3} />
              ) : timelineQ.error ? (
                <ErrorState error={timelineQ.error} />
              ) : (
                <AuditTimeline
                  items={(timelineQ.data ?? []).map((ev) => ({
                    id: ev.id,
                    title: `${ev.event} (${ev.from_state ?? "NEW"} → ${ev.to_state})`,
                    timestamp: ev.recorded_at,
                    actor: `${ev.actor_type}:${ev.actor_id}`,
                    details: ev.details,
                  }))}
                />
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <ConfirmationDialog
        open={Boolean(dialogMode)}
        onOpenChange={(open) => {
          if (!open) setDialogMode(null);
        }}
        title={
          dialogMode === "approve"
            ? "Approve Temporary Hold"
            : dialogMode === "second-approve"
              ? "Second Approval (Account-Level Hold)"
              : dialogMode === "reject"
                ? "Reject Hold Proposal"
                : "Record Final SOP Hold Decision"
        }
        description="This consequential operation is validated server-side against maker-checker rules and recorded in the immutable audit chain."
        confirmLabel="Confirm Operation"
        variant={dialogMode === "reject" ? "destructive" : "teal"}
        requireRemarks={dialogMode === "reject" || dialogMode === "decide"}
        remarksMinLength={3}
        loading={actionMut.isPending}
        errorMessage={modalError}
        onConfirm={async (remarks) => {
          await actionMut.mutateAsync(remarks);
        }}
      >
        {dialogMode === "decide" && (
          <div className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="hold-decide-select">SOP Decision</Label>
              <NativeSelect
                id="hold-decide-select"
                value={decideChoice}
                onChange={(e) => setDecideChoice(e.target.value as typeof decideChoice)}
              >
                <option value="REMOVE">REMOVE (Release Hold)</option>
                <option value="CONTINUE_AND_REPORT">CONTINUE_AND_REPORT (Report to NCRP/FIU)</option>
                <option value="COMPLY_LEA">COMPLY_LEA (Follow LEA Directive)</option>
              </NativeSelect>
            </div>
            {decideChoice === "REMOVE" && (
              <label className="flex items-center gap-2 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={releasedGenuine}
                  onChange={(e) => setReleasedGenuine(e.target.checked)}
                />
                Mark account released as genuine (decays consortium suspicion)
              </label>
            )}
            {decideChoice === "CONTINUE_AND_REPORT" && (
              <div className="space-y-1">
                <Label htmlFor="ncrp-ack">NCRP Acknowledgement Ref (Optional)</Label>
                <Input id="ncrp-ack" value={ncrpAckRef} onChange={(e) => setNcrpAckRef(e.target.value)} />
              </div>
            )}
          </div>
        )}
      </ConfirmationDialog>
    </div>
  );
}
