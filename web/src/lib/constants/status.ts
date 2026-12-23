export type StatusDomain =
  | "alert"
  | "payment"
  | "case"
  | "hold"
  | "model"
  | "policy"
  | "trace"
  | "recommendation"
  | "draft"
  | "report"
  | "account";

export type Tone = "neutral" | "info" | "success" | "warning" | "danger";

export interface StatusMeta {
  label: string;
  tone: Tone;
}

const ALERT_STATUS_MAP: Record<string, StatusMeta> = {
  OPEN: { label: "Open", tone: "warning" },
  LINKED: { label: "Linked to Case", tone: "info" },
  DISMISSED: { label: "Dismissed", tone: "neutral" },
};

const PAYMENT_STATE_MAP: Record<string, StatusMeta> = {
  APPROVED: { label: "Approved", tone: "success" },
  DELAYED: { label: "Delayed (Cooling)", tone: "warning" },
  AWAITING_TRUSTED_CONFIRMATION: { label: "Awaiting Trusted Contact", tone: "warning" },
  UNDER_REVIEW: { label: "Under Review", tone: "danger" },
  DECLINED: { label: "Declined", tone: "danger" },
  CANCELLED: { label: "Cancelled", tone: "neutral" },
  EXPIRED: { label: "Expired", tone: "neutral" },
  EXECUTED: { label: "Executed", tone: "success" },
  FAILED: { label: "Failed", tone: "danger" },
};

const CASE_STATUS_MAP: Record<string, StatusMeta> = {
  NEW: { label: "New", tone: "warning" },
  IN_REVIEW: { label: "In Review", tone: "info" },
  ACTION_PENDING_APPROVAL: { label: "Pending Approval", tone: "warning" },
  ACTIONED: { label: "Actioned", tone: "info" },
  CLOSED_CONFIRMED: { label: "Closed (Confirmed)", tone: "danger" },
  CLOSED_FALSE_POSITIVE: { label: "Closed (False Positive)", tone: "success" },
  CLOSED_NO_ACTION: { label: "Closed (No Action)", tone: "neutral" },
};

const HOLD_STATE_MAP: Record<string, StatusMeta> = {
  PROPOSED: { label: "Proposed", tone: "warning" },
  PENDING_SECOND_APPROVAL: { label: "Pending 2nd Approval", tone: "warning" },
  REJECTED_PROPOSAL: { label: "Proposal Rejected", tone: "neutral" },
  ACTIVE_AWAITING_EXPLANATION: { label: "Active (Awaiting Explanation)", tone: "info" },
  UNDER_REVIEW: { label: "Under SOP Review", tone: "warning" },
  CONTINUED_REPORTED: { label: "Continued & Reported", tone: "danger" },
  LEA_DIRECTED: { label: "LEA Directed", tone: "danger" },
  RELEASED: { label: "Released", tone: "success" },
  AUTO_RELEASED: { label: "Auto-Released", tone: "success" },
};

const MODEL_STATUS_MAP: Record<string, StatusMeta> = {
  REGISTERED: { label: "Registered", tone: "neutral" },
  SHADOW: { label: "Shadow", tone: "info" },
  CHAMPION: { label: "Champion", tone: "success" },
  RETIRED: { label: "Retired", tone: "neutral" },
};

const POLICY_STATUS_MAP: Record<string, StatusMeta> = {
  DRAFT: { label: "Draft", tone: "neutral" },
  PENDING_APPROVAL: { label: "Pending Approval", tone: "warning" },
  SHADOW: { label: "Shadow", tone: "info" },
  ACTIVE: { label: "Active", tone: "success" },
  RETIRED: { label: "Retired", tone: "neutral" },
};

const ACCOUNT_STATUS_MAP: Record<string, StatusMeta> = {
  ACTIVE: { label: "Active", tone: "success" },
  DORMANT: { label: "Dormant", tone: "warning" },
  CLOSED: { label: "Closed", tone: "neutral" },
};

const TRACE_STATUS_MAP: Record<string, StatusMeta> = {
  QUEUED: { label: "Queued", tone: "neutral" },
  RUNNING: { label: "Running", tone: "info" },
  DONE: { label: "Completed", tone: "success" },
  FAILED: { label: "Failed", tone: "danger" },
};

const RECOMMENDATION_STATUS_MAP: Record<string, StatusMeta> = {
  PENDING: { label: "Pending Review", tone: "warning" },
  ACCEPTED: { label: "Accepted (Hold Proposed)", tone: "success" },
  REJECTED: { label: "Rejected", tone: "neutral" },
  EXPIRED: { label: "Expired", tone: "neutral" },
};

const DRAFT_STATUS_MAP: Record<string, StatusMeta> = {
  DRAFT: { label: "Draft — Needs Review", tone: "warning" },
  APPROVED: { label: "Approved", tone: "success" },
  REJECTED: { label: "Rejected", tone: "danger" },
  SUPERSEDED: { label: "Superseded", tone: "neutral" },
};

const REPORT_STATUS_MAP: Record<string, StatusMeta> = {
  DRAFT: { label: "Draft", tone: "warning" },
  READY: { label: "Approved / Ready", tone: "success" },
  FILED_SIMULATED: { label: "Filed (Simulated)", tone: "info" },
  SUBMITTED_SIMULATED: { label: "Submitted (Simulated)", tone: "info" },
};

const DOMAIN_MAPS: Record<StatusDomain, Record<string, StatusMeta>> = {
  alert: ALERT_STATUS_MAP,
  payment: PAYMENT_STATE_MAP,
  case: CASE_STATUS_MAP,
  hold: HOLD_STATE_MAP,
  model: MODEL_STATUS_MAP,
  policy: POLICY_STATUS_MAP,
  trace: TRACE_STATUS_MAP,
  recommendation: RECOMMENDATION_STATUS_MAP,
  draft: DRAFT_STATUS_MAP,
  report: REPORT_STATUS_MAP,
  account: ACCOUNT_STATUS_MAP,
};

export const TONE_CLASSES: Record<Tone, string> = {
  neutral: "bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-600",
  info: "bg-sky-50 text-sky-900 border-sky-300 dark:bg-sky-950/60 dark:text-sky-200 dark:border-sky-700",
  success: "bg-emerald-50 text-emerald-900 border-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-200 dark:border-emerald-700",
  warning: "bg-amber-50 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-700",
  danger: "bg-red-50 text-red-900 border-red-300 dark:bg-red-950/60 dark:text-red-200 dark:border-red-700",
};

export function getStatusMeta(domain: StatusDomain, value: string): StatusMeta {
  const map = DOMAIN_MAPS[domain];
  return map[value] ?? { label: value.replaceAll("_", " "), tone: "neutral" };
}
