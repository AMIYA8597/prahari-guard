"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Bot, CheckCircle2, FileText, Lock, XCircle } from "lucide-react";
import { useMemo, useState } from "react";
import { ConfirmationDialog } from "@/components/shared/ConfirmationDialog";
import { ErrorState } from "@/components/shared/ErrorState";
import { EvidenceReference } from "@/components/shared/EvidenceReference";
import { LoadingSkeleton } from "@/components/shared/LoadingSkeleton";
import { FeatureFlagGate, PermissionGate } from "@/components/shared/PermissionGate";
import { StatusBadge } from "@/components/shared/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, NativeSelect, Textarea } from "@/components/ui/input";
import { useAuth } from "@/lib/auth/auth-context";
import { formatApiErrorMessage } from "@/lib/api/errors";
import { getFeatureFlags } from "@/lib/constants/features";
import { formatIstDateTime } from "@/lib/formatters/dates";
import { hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";
import { queryKeys } from "@/lib/query/query-keys";
import {
  AiDraftListOutSchema,
  AiDraftOutSchema,
  EvidenceBundleOutSchema,
  type AiDraftListOut,
  type AiDraftOut,
  type EvidenceBundleOut,
  type EvidenceItemOut,
} from "@/types/api/contracts";
import { apiPath } from "@/lib/api/path";

interface EditableClaim {
  text: string;
  evidence_ids: string[];
}

export function InvestigatorPanel({
  caseId,
  caseNumber,
}: {
  caseId: string;
  caseNumber: string;
}) {
  const { me, apiClient } = useAuth();
  const flags = getFeatureFlags();

  const canReadEvidence = hasPermission(me?.permissions, PERMISSIONS.INVESTIGATOR_READ_EVIDENCE);
  const canWriteDraft = hasPermission(me?.permissions, PERMISSIONS.INVESTIGATOR_WRITE_DRAFT);
  const canReviewDraft = hasPermission(me?.permissions, PERMISSIONS.INVESTIGATOR_REVIEW_DRAFT);

  const [draftKind, setDraftKind] = useState<"CASE_NARRATIVE" | "CUSTOMER_NOTICE" | "STR_DRAFT" | "NCRP_SUMMARY">(
    "CASE_NARRATIVE",
  );
  const [language, setLanguage] = useState<"en" | "hi" | "bn">("en");
  const [question, setQuestion] = useState(
    "Prepare an evidence-grounded fraud investigation summary highlighting observed facts, missing evidence, and policy boundaries.",
  );
  const [selectedEvidence, setSelectedEvidence] = useState<EvidenceItemOut | null>(null);
  const [draftBody, setDraftBody] = useState("");
  const [claims, setClaims] = useState<EditableClaim[]>([]);
  const [submittedDraft, setSubmittedDraft] = useState<AiDraftOut | null>(null);
  const [reviewAction, setReviewAction] = useState<"approve" | "reject" | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [synthError, setSynthError] = useState<string | null>(null);
  const [manualDraftId, setManualDraftId] = useState("");

  const bundleQ = useQuery({
    queryKey: queryKeys.evidenceBundle(caseId),
    enabled: canReadEvidence,
    queryFn: () =>
      apiClient.get<EvidenceBundleOut>(apiPath`/v1/investigator/cases/${caseId}/evidence-bundle`, {
        schema: EvidenceBundleOutSchema,
      }),
  });

  const draftsQ = useQuery({
    queryKey: queryKeys.caseDrafts(caseId),
    enabled: canReadEvidence,
    queryFn: () =>
      apiClient.get<AiDraftListOut>(apiPath`/v1/investigator/cases/${caseId}/drafts`, {
        schema: AiDraftListOutSchema,
      }),
  });

  const generateServerDraftMut = useMutation({
    mutationFn: () =>
      apiClient.post<AiDraftOut>(
        apiPath`/v1/investigator/cases/${caseId}/drafts:generate`,
        {
          kind: draftKind,
          language,
          question: question.trim() || null,
        },
        { schema: AiDraftOutSchema },
      ),
    onSuccess: async (draft) => {
      setSynthError(null);
      setSubmittedDraft(draft);
      const bodyStr = typeof draft.content?.body === "string" ? draft.content.body : "";
      const rawClaims = Array.isArray(draft.content?.claims)
        ? (draft.content.claims as Array<{ text?: string; evidence_ids?: string[] }>)
        : [];
      setDraftBody(bodyStr);
      setClaims(
        rawClaims.map((c) => ({
          text: String(c.text ?? ""),
          evidence_ids: Array.isArray(c.evidence_ids) ? c.evidence_ids.map(String) : [],
        })),
      );
      await draftsQ.refetch();
    },
    onError: (err) => setSynthError(formatApiErrorMessage(err)),
  });

  const validEvidenceIds = useMemo(
    () => new Set((bundleQ.data?.items ?? []).map((i) => i.evidence_id)),
    [bundleQ.data],
  );

  const invalidClaimCitations = useMemo(() => {
    const bad: string[] = [];
    for (const c of claims) {
      for (const eid of c.evidence_ids) {
        if (!validEvidenceIds.has(eid)) {
          bad.push(eid);
        }
      }
    }
    return bad;
  }, [claims, validEvidenceIds]);

  const handleSynthesizeFromBundle = () => {
    setSynthError(null);
    const items = bundleQ.data?.items ?? [];
    if (items.length === 0) {
      setSynthError("Insufficient context: no evidence items exist in the case evidence bundle.");
      return;
    }

    const headingPrefix =
      language === "hi"
        ? `[DRAFT — NON-BINDING | मसौदा: मानव समीक्षा आवश्यक] केस ${caseNumber}`
        : language === "bn"
          ? `[DRAFT — NON-BINDING | খসড়া: মানব পর্যালোচনা আবশ্যক] কেস ${caseNumber}`
          : `[DRAFT — NON-BINDING | REQUIRES HUMAN REVIEW] Investigation Summary for ${caseNumber}`;

    const generatedClaims: EditableClaim[] = items.slice(0, 5).map((item) => ({
      text: `Observed ${item.kind} record (${item.evidence_id}): ${item.summary}.`,
      evidence_ids: [item.evidence_id],
    }));

    const bodyLines = [
      headingPrefix,
      "",
      `Focus: ${question}`,
      "",
      "Grounded Observations:",
      ...generatedClaims.map((c, idx) => `${idx + 1}. ${c.text} [${c.evidence_ids.join(", ")}]`),
      "",
      "Limitations & Governance:",
      "- Risk scores and graph signals are investigative indicators, not conclusive proof of fraud.",
      "- Any temporary hold or STR/NCRP filing requires explicit human approval through Part 1 workflows.",
    ];

    setClaims(generatedClaims);
    setDraftBody(bodyLines.join("\n"));
  };

  const persistDraftMut = useMutation({
    mutationFn: () =>
      apiClient.post<AiDraftOut>(
        apiPath`/v1/investigator/cases/${caseId}/drafts`,
        {
          kind: draftKind,
          language,
          // Honest provenance (R1): this body was assembled in the browser from the evidence
          // bundle and/or edited by the analyst; it is never attributed to an AI model. Drafts
          // produced by the model are persisted server-side by `drafts:generate`.
          model: "analyst-composed:evidence-template",
          prompt_version: "web-template-v1",
          content: {
            body: draftBody,
            claims: claims.map((c) => ({
              text: c.text,
              evidence_ids: c.evidence_ids,
            })),
          },
        },
        { schema: AiDraftOutSchema },
      ),
    onSuccess: (draft) => {
      setSubmittedDraft(draft);
    },
  });

  const reviewDraftMut = useMutation({
    mutationFn: ({ action, comment }: { action: "approve" | "reject"; comment: string }) => {
      const targetId = submittedDraft?.id || manualDraftId.trim();
      if (!targetId) throw new Error("No draft ID provided for review");
      return apiClient.post<AiDraftOut>(
        apiPath`/v1/investigator/drafts/${targetId}:${action}`,
        { comment: comment || null },
        { schema: AiDraftOutSchema },
      );
    },
    onSuccess: (updated) => {
      setSubmittedDraft(updated);
      setManualDraftId("");
      setReviewAction(null);
      setReviewError(null);
    },
    onError: (err) => setReviewError(formatApiErrorMessage(err)),
  });

  if (!flags.AI_INVESTIGATION_ASSIST) {
    return (
      <Card>
        <CardContent className="p-5 text-xs text-[var(--ink-muted)]">
          AI Investigator assistance is currently disabled by feature flag (<code className="font-mono">AI_INVESTIGATION_ASSIST</code>). Standard manual case workflows remain fully operational.
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <Card className="border-teal-300 dark:border-teal-800">
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Bot className="h-5 w-5 text-[var(--brand-teal)]" aria-hidden="true" />
              <CardTitle>Evidence-Grounded AI Investigator</CardTitle>
            </div>
            <span className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
              <Lock className="h-3 w-3" aria-hidden="true" />
              Read-Only · Drafts Require Human Approval
            </span>
          </div>
          <CardDescription>
            Every factual claim must reference verified <code className="font-mono">EV:&lt;KIND&gt;:&lt;id&gt;</code> items from{" "}
            <code className="font-mono">GET /v1/investigator/cases/&#123;case_id&#125;/evidence-bundle</code>. Part 1 rejects unknown citations with{" "}
            <code className="font-mono">422 unknown_evidence</code>.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {!canReadEvidence ? (
            <div className="rounded-md border border-slate-300 bg-[var(--bg-subtle)] p-3 text-xs text-[var(--ink-secondary)]">
              Your role does not hold <code className="font-mono">investigator:read_evidence</code>. You can review submitted drafts if you hold{" "}
              <code className="font-mono">investigator:review_draft</code>, or inspect case evidence via the standard case tabs.
            </div>
          ) : bundleQ.isLoading ? (
            <LoadingSkeleton rows={3} />
          ) : bundleQ.error ? (
            <ErrorState title="Evidence bundle unavailable" error={bundleQ.error} onRetry={() => void bundleQ.refetch()} />
          ) : (
            <>
              <div className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 p-3">
                <p className="text-xs font-semibold">
                  Retrieved Case Evidence ({bundleQ.data?.items.length ?? 0} verified items)
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {(bundleQ.data?.items ?? []).map((item) => (
                    <EvidenceReference
                      key={item.evidence_id}
                      evidenceId={item.evidence_id}
                      summary={item.summary}
                      onSelect={() => setSelectedEvidence(item)}
                    />
                  ))}
                  {(bundleQ.data?.items.length ?? 0) === 0 && (
                    <span className="text-xs text-[var(--ink-muted)]">No evidence items returned for this case.</span>
                  )}
                </div>
                {selectedEvidence && (
                  <div className="mt-3 rounded border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold">{selectedEvidence.evidence_id}</span>
                      <span className="text-[11px] text-[var(--ink-muted)]">{selectedEvidence.kind}</span>
                    </div>
                    <p className="mt-1 text-[var(--ink-secondary)]">{selectedEvidence.summary}</p>
                    <pre className="mt-2 max-h-40 overflow-auto rounded bg-[var(--bg-subtle)] p-2 font-mono text-[11px]">
                      {JSON.stringify(selectedEvidence.data, null, 2)}
                    </pre>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="space-y-1">
                  <Label htmlFor="ai-draft-kind">Draft Kind</Label>
                  <NativeSelect
                    id="ai-draft-kind"
                    value={draftKind}
                    onChange={(e) => setDraftKind(e.target.value as typeof draftKind)}
                  >
                    {flags.AI_CASE_SUMMARY && <option value="CASE_NARRATIVE">Case Narrative</option>}
                    {flags.AI_NOTICE_DRAFTING && <option value="CUSTOMER_NOTICE">Customer Notice</option>}
                    <option value="STR_DRAFT">STR-Style Summary</option>
                    <option value="NCRP_SUMMARY">NCRP-Style Summary</option>
                  </NativeSelect>
                </div>
                <FeatureFlagGate flag="AI_MULTILINGUAL_DRAFTING">
                  <div className="space-y-1">
                    <Label htmlFor="ai-draft-lang">Language</Label>
                    <NativeSelect
                      id="ai-draft-lang"
                      value={language}
                      onChange={(e) => setLanguage(e.target.value as "en" | "hi" | "bn")}
                    >
                      <option value="en">English (en)</option>
                      <option value="hi">Hindi (hi)</option>
                      <option value="bn">Bengali (bn)</option>
                    </NativeSelect>
                  </div>
                </FeatureFlagGate>
                <div className="flex flex-wrap items-end gap-2">
                  {canWriteDraft && (
                    <Button
                      type="button"
                      variant="teal"
                      disabled={generateServerDraftMut.isPending}
                      onClick={() => generateServerDraftMut.mutate()}
                      className="flex-1"
                    >
                      <Bot className="h-3.5 w-3.5" />
                      {generateServerDraftMut.isPending ? "Generating..." : "Generate via Backend AI"}
                    </Button>
                  )}
                  <Button type="button" variant="outline" onClick={handleSynthesizeFromBundle} className="flex-1">
                    <FileText className="h-3.5 w-3.5" />
                    Synthesize Grounded Draft
                  </Button>
                </div>
              </div>

              <div className="space-y-1">
                <Label htmlFor="ai-question">Investigation Prompt / Focus</Label>
                <Input
                  id="ai-question"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Describe the investigation summary or draft focus..."
                />
              </div>

              {synthError && (
                <div role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                  {synthError}
                </div>
              )}

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label htmlFor="ai-draft-body">Editable Draft Narrative ([DRAFT — NON-BINDING])</Label>
                  {invalidClaimCitations.length > 0 && (
                    <span className="inline-flex items-center gap-1 text-xs text-red-700 font-medium">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      Unverified citation: {invalidClaimCitations.join(", ")}
                    </span>
                  )}
                </div>
                <Textarea
                  id="ai-draft-body"
                  rows={8}
                  value={draftBody}
                  onChange={(e) => setDraftBody(e.target.value)}
                  placeholder="Generate or compose an evidence-grounded draft..."
                />
              </div>

              {claims.length > 0 && (
                <div className="space-y-2">
                  <p className="text-xs font-semibold text-[var(--ink-muted)]">
                    Claim-to-Evidence Citations ({claims.length})
                  </p>
                  {claims.map((claim, idx) => (
                    <div key={idx} className="rounded border border-[var(--border-subtle)] p-2.5 space-y-1.5 text-xs">
                      <Input
                        value={claim.text}
                        aria-label={`Claim ${idx + 1} statement`}
                        onChange={(e) => {
                          const next = [...claims];
                          next[idx] = { ...claim, text: e.target.value };
                          setClaims(next);
                        }}
                      />
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-[var(--ink-muted)]">Citations:</span>
                        {claim.evidence_ids.map((eid) => (
                          <EvidenceReference
                            key={eid}
                            evidenceId={eid}
                            onSelect={() => {
                              const found = bundleQ.data?.items.find((i) => i.evidence_id === eid);
                              if (found) setSelectedEvidence(found);
                            }}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <PermissionGate
                grantedPermissions={me?.permissions}
                permission={PERMISSIONS.INVESTIGATOR_WRITE_DRAFT}
                fallback={
                  <p className="text-[11px] text-[var(--ink-muted)]">
                    Persisting AI drafts requires <code className="font-mono">investigator:write_draft</code> scope ({String(canWriteDraft)}).
                  </p>
                }
              >
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Button
                    onClick={() => persistDraftMut.mutate()}
                    disabled={persistDraftMut.isPending || !draftBody.trim() || claims.length === 0}
                  >
                    {persistDraftMut.isPending ? "Validating & Saving Draft..." : "Submit Draft for Human Review"}
                  </Button>
                </div>
              </PermissionGate>

              {persistDraftMut.error && (
                <ErrorState title="Draft submission rejected by backend" error={persistDraftMut.error} />
              )}
            </>
          )}

          {canReviewDraft && (!submittedDraft || submittedDraft.status === "DRAFT") && (
            <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 p-4 space-y-3">
              <p className="text-xs font-semibold">Human Review Workflow (Nodal / Compliance Officer)</p>
              <p className="text-[11px] text-[var(--ink-muted)]">
                Review a pending AI draft submitted by the Layer 2 Investigator service (<code className="font-mono">POST /v1/investigator/drafts/&#123;draft_id&#125;:approve</code> or <code className="font-mono">:reject</code>).
              </p>
              {!submittedDraft && (
                <div className="space-y-1">
                  <Label htmlFor="manual-draft-id">Pending Draft UUID</Label>
                  <Input
                    id="manual-draft-id"
                    value={manualDraftId}
                    onChange={(e) => setManualDraftId(e.target.value)}
                    placeholder="Enter AI draft UUID to approve or reject..."
                    className="font-mono text-xs"
                  />
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="teal"
                  disabled={!submittedDraft && manualDraftId.trim().length < 10}
                  onClick={() => {
                    setReviewError(null);
                    setReviewAction("approve");
                  }}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Approve Draft
                </Button>
                <Button
                  size="sm"
                  variant="destructive"
                  disabled={!submittedDraft && manualDraftId.trim().length < 10}
                  onClick={() => {
                    setReviewError(null);
                    setReviewAction("reject");
                  }}
                >
                  <XCircle className="h-3.5 w-3.5" />
                  Reject Draft
                </Button>
              </div>
            </div>
          )}

          {submittedDraft && (
            <div className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)]/50 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold">Persisted Draft {submittedDraft.id}</p>
                  <p className="text-[11px] font-mono text-[var(--ink-muted)]">
                    {submittedDraft.kind} · lang={submittedDraft.language} · {formatIstDateTime(submittedDraft.created_at, true)}
                  </p>
                </div>
                <StatusBadge domain="draft" status={submittedDraft.status} />
              </div>

              {submittedDraft.review_comment && (
                <p className="text-xs text-[var(--ink-secondary)]">
                  Reviewer comment: {submittedDraft.review_comment}
                </p>
              )}

              {submittedDraft.status === "DRAFT" && !canReviewDraft && (
                <p className="text-[11px] text-[var(--ink-muted)]">
                  Awaiting review by an authorised Nodal Officer or Compliance Officer (<code className="font-mono">investigator:review_draft</code>).
                </p>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <ConfirmationDialog
        open={Boolean(reviewAction)}
        onOpenChange={(open) => {
          if (!open) setReviewAction(null);
        }}
        title={reviewAction === "approve" ? "Approve Investigator Draft" : "Reject Investigator Draft"}
        description="Confirm human review decision via Part 1 /v1/investigator/drafts/{id}. AI drafts cannot approve themselves."
        confirmLabel={reviewAction === "approve" ? "Approve Draft" : "Reject Draft"}
        variant={reviewAction === "reject" ? "destructive" : "teal"}
        requireRemarks={reviewAction === "reject"}
        loading={reviewDraftMut.isPending}
        errorMessage={reviewError}
        onConfirm={async (comment) => {
          if (!reviewAction) return;
          await reviewDraftMut.mutateAsync({ action: reviewAction, comment });
        }}
      />
    </div>
  );
}
