import { z } from "zod";

export const MeResponseSchema = z.object({
  principal_id: z.string(),
  kind: z.string(),
  tenant_id: z.string().uuid(),
  tenant_code: z.string(),
  tenant_kind: z.enum(["BANK", "CONSORTIUM_HUB", "PLATFORM"]),
  roles: z.array(z.string()),
  permissions: z.array(z.string()),
  display_name: z.string(),
  aal: z.string().nullable().optional(),
});
export type MeResponse = z.infer<typeof MeResponseSchema>;

export const AlertOutSchema = z.object({
  id: z.string().uuid(),
  kind: z.string(),
  severity: z.enum(["LOW", "MEDIUM", "HIGH", "CRITICAL"]),
  subject_account_id: z.string().uuid().nullable().optional(),
  decision_id: z.string().uuid().nullable().optional(),
  score: z.number().nullable().optional(),
  reason_codes: z.array(z.string()),
  dedupe_key: z.string(),
  status: z.enum(["OPEN", "LINKED", "DISMISSED"]),
  case_id: z.string().uuid().nullable().optional(),
  created_at: z.string(),
});
export type AlertOut = z.infer<typeof AlertOutSchema>;

export const AlertListOutSchema = z.object({
  items: z.array(AlertOutSchema),
  next_cursor: z.string().nullable().optional(),
  has_more: z.boolean(),
});
export type AlertListOut = z.infer<typeof AlertListOutSchema>;

export const PaymentEventOutSchema = z.object({
  id: z.string().uuid(),
  from_state: z.string().nullable().optional(),
  to_state: z.string(),
  event: z.string(),
  actor_type: z.string(),
  actor_id: z.string(),
  effective_at: z.string(),
  recorded_at: z.string(),
  details: z.record(z.string(), z.unknown()),
});
export type PaymentEventOut = z.infer<typeof PaymentEventOutSchema>;

export const PaymentDecisionDetailOutSchema = z.object({
  id: z.string().uuid(),
  txn_ref: z.string(),
  created_at: z.string(),
  payer_account_id: z.string().uuid(),
  payer_customer_id: z.string().uuid(),
  amount_paise: z.number().int(),
  rail: z.string(),
  action: z.string(),
  obligations: z.array(z.string()),
  delay_seconds: z.number().int().nullable().optional(),
  reason_codes: z.array(z.string()),
  payer_score: z.number(),
  payee_score: z.number().nullable().optional(),
  policy_version: z.string(),
  state: z.string(),
  state_changed_at: z.string(),
  release_at: z.string().nullable().optional(),
  confirm_expires_at: z.string().nullable().optional(),
  next_deadline_at: z.string().nullable().optional(),
  degraded: z.boolean(),
  version: z.number().int(),
  timeline: z.array(PaymentEventOutSchema).default([]),
});
export type PaymentDecisionDetailOut = z.infer<typeof PaymentDecisionDetailOutSchema>;

export const PaymentDecisionListOutSchema = z.object({
  items: z.array(PaymentDecisionDetailOutSchema),
  next_cursor: z.string().nullable().optional(),
  has_more: z.boolean(),
});
export type PaymentDecisionListOut = z.infer<typeof PaymentDecisionListOutSchema>;

export const ScorePaymentResponseSchema = z.object({
  decision_id: z.string().uuid(),
  action: z.string(),
  state: z.string(),
  obligations: z.array(z.string()),
  delay_seconds: z.number().int().nullable().optional(),
  confirm_expires_at: z.string().nullable().optional(),
  release_at: z.string().nullable().optional(),
  payer_risk: z.object({
    score: z.number(),
    band: z.string(),
    model: z.string(),
  }),
  payee_risk: z.object({
    score: z.number(),
    band: z.string(),
    basis: z.string(),
    consortium_level: z.string().nullable().optional(),
  }),
  reasons: z.array(z.string()),
  customer_message: z
    .object({
      template_id: z.string(),
      language: z.string(),
      text: z.string(),
    })
    .nullable()
    .optional(),
  policy_version: z.string(),
  degraded: z.boolean(),
  server_latency_ms: z.number(),
});
export type ScorePaymentResponse = z.infer<typeof ScorePaymentResponseSchema>;

export const CaseOutSchema = z.object({
  id: z.string().uuid(),
  case_number: z.string(),
  kind: z.string(),
  status: z.string(),
  priority: z.number().int(),
  assignee_user_id: z.string().uuid().nullable().optional(),
  subject_account_id: z.string().uuid().nullable().optional(),
  opened_at: z.string(),
  sla_due_at: z.string(),
  closed_at: z.string().nullable().optional(),
  closure_reason: z.string().nullable().optional(),
  version: z.number().int(),
  str_missing_check_scheduled: z.boolean().nullable().optional(),
});
export type CaseOut = z.infer<typeof CaseOutSchema>;

export const CaseListOutSchema = z.object({
  items: z.array(CaseOutSchema),
  next_cursor: z.string().nullable().optional(),
  has_more: z.boolean(),
});
export type CaseListOut = z.infer<typeof CaseListOutSchema>;

export const CaseNoteOutSchema = z.object({
  id: z.string().uuid(),
  author_user_id: z.string().uuid(),
  body: z.string(),
  created_at: z.string(),
});
export type CaseNoteOut = z.infer<typeof CaseNoteOutSchema>;

export const CaseEventOutSchema = z.object({
  id: z.string().uuid(),
  event: z.string(),
  actor_type: z.string(),
  actor_id: z.string(),
  at: z.string(),
  details: z.record(z.string(), z.unknown()),
});
export type CaseEventOut = z.infer<typeof CaseEventOutSchema>;

export const CaseDetailOutSchema = z.object({
  case: CaseOutSchema,
  alerts: z.array(AlertOutSchema),
  notes: z.array(CaseNoteOutSchema),
  timeline: z.array(CaseEventOutSchema),
});
export type CaseDetailOut = z.infer<typeof CaseDetailOutSchema>;

export const MuleProfileOutSchema = z.object({
  account_id: z.string().uuid(),
  as_of: z.string(),
  score: z.number(),
  model: z.string(),
  top_reasons: z.array(z.string()),
  account_age_days: z.number().int(),
  credits_24h_count: z.number().int(),
  credits_24h_paise: z.number().int(),
  distinct_payers_24h: z.number().int(),
  distinct_payer_banks_24h: z.number().int(),
  pass_through_ratio_1h: z.number().nullable().optional(),
  median_dwell_minutes: z.number().nullable().optional(),
  credits_30d_paise: z.number().int(),
  declared_ratio_30d: z.number().nullable().optional(),
  dormant_reactivated: z.boolean(),
  new_device_before_burst: z.boolean(),
});
export type MuleProfileOut = z.infer<typeof MuleProfileOutSchema>;

export const GraphNodeOutSchema = z.object({
  id: z.string(),
  account_id: z.string().uuid().nullable().optional(),
  bank_code: z.string().nullable().optional(),
  is_root: z.boolean().default(false),
  is_external: z.boolean().default(false),
});
export type GraphNodeOut = z.infer<typeof GraphNodeOutSchema>;

export const GraphEdgeOutSchema = z.object({
  txn_id: z.string().uuid(),
  source: z.string(),
  target: z.string(),
  amount_paise: z.number().int(),
  rail: z.string(),
  direction: z.string(),
  rrn: z.string().nullable().optional(),
  occurred_at: z.string(),
});
export type GraphEdgeOut = z.infer<typeof GraphEdgeOutSchema>;

export const AccountNeighbourhoodOutSchema = z.object({
  root_account_id: z.string().uuid(),
  hops: z.number().int(),
  nodes: z.array(GraphNodeOutSchema),
  edges: z.array(GraphEdgeOutSchema),
  truncated: z.boolean(),
});
export type AccountNeighbourhoodOut = z.infer<typeof AccountNeighbourhoodOutSchema>;

export const TraceOutSchema = z.object({
  id: z.string().uuid(),
  complaint_id: z.string().uuid(),
  strategy: z.string(),
  status: z.string(),
  started_at: z.string().nullable().optional(),
  finished_at: z.string().nullable().optional(),
  truncated: z.boolean(),
  total_seed_paise: z.number().int().nullable().optional(),
  total_recoverable_paise: z.number().int().nullable().optional(),
  total_exited_paise: z.number().int().nullable().optional(),
  total_untraceable_paise: z.number().int().nullable().optional(),
  summary: z.record(z.string(), z.unknown()).nullable().optional(),
});
export type TraceOut = z.infer<typeof TraceOutSchema>;

export const TraceRecommendationOutSchema = z.object({
  id: z.string().uuid(),
  trace_id: z.string().uuid(),
  account_id: z.string().uuid(),
  hop: z.number().int(),
  tainted_paise: z.number().int(),
  recoverable_paise: z.number().int(),
  first_arrival_at: z.string(),
  rank: z.number().int(),
  status: z.string(),
  hold_id: z.string().uuid().nullable().optional(),
  created_at: z.string(),
});
export type TraceRecommendationOut = z.infer<typeof TraceRecommendationOutSchema>;

export const TraceRecommendationsListOutSchema = z.object({
  trace_id: z.string().uuid(),
  items: z.array(TraceRecommendationOutSchema),
});
export type TraceRecommendationsListOut = z.infer<typeof TraceRecommendationsListOutSchema>;

export const NoticeOutSchema = z.object({
  id: z.string().uuid(),
  hold_id: z.string().uuid().nullable(),
  decision_id: z.string().uuid().nullable(),
  template_id: z.string(),
  template_version: z.string(),
  language: z.string(),
  channel: z.string(),
  body: z.string(),
  due_at: z.string(),
  sent_at: z.string().nullable(),
  delivery_status: z.string(),
  created_at: z.string(),
});
export type NoticeOut = z.infer<typeof NoticeOutSchema>;

export const HoldOutSchema = z.object({
  hold_id: z.string().uuid(),
  id: z.string().uuid(),
  case_id: z.string().uuid().nullable(),
  account_id: z.string().uuid(),
  scope: z.enum(["AMOUNT", "ACCOUNT"]),
  amount_paise: z.number().int().nullable(),
  effective_amount_paise: z.number().int().nullable(),
  basis: z.string(),
  linked_txn_refs: z.array(z.string()),
  reason_codes: z.array(z.string()),
  justification: z.string().nullable(),
  state: z.string(),
  sop_version: z.string(),
  proposed_by: z.string(),
  proposed_at: z.string(),
  approved_by: z.string().uuid().nullable(),
  approved_at: z.string().nullable(),
  second_approved_by: z.string().uuid().nullable(),
  second_approved_at: z.string().nullable(),
  placed_at: z.string().nullable(),
  notify_due_at: z.string().nullable(),
  notified_at: z.string().nullable(),
  explanation_due_at: z.string().nullable(),
  explanation_received_at: z.string().nullable(),
  decision_due_at: z.string().nullable(),
  decided_at: z.string().nullable(),
  decision: z.string().nullable(),
  decision_notify_due_at: z.string().nullable(),
  decision_notified_at: z.string().nullable(),
  reference_date: z.string().nullable(),
  ncrp_reported_at: z.string().nullable(),
  ncrp_ack_ref: z.string().nullable(),
  auto_release_at: z.string().nullable(),
  max_expiry_at: z.string().nullable(),
  released_at: z.string().nullable(),
  release_reason: z.string().nullable(),
  next_deadline_at: z.string().nullable(),
  next_deadline_kind: z.string().nullable(),
  retention_until: z.string().nullable(),
  version: z.number().int(),
  notices: z.array(NoticeOutSchema).default([]),
});
export type HoldOut = z.infer<typeof HoldOutSchema>;

export const HoldListOutSchema = z.object({
  items: z.array(HoldOutSchema),
  next_cursor: z.string().nullable(),
  has_more: z.boolean(),
});
export type HoldListOut = z.infer<typeof HoldListOutSchema>;

export const HoldEventOutSchema = z.object({
  id: z.string().uuid(),
  from_state: z.string().nullable(),
  to_state: z.string(),
  event: z.string(),
  actor_type: z.string(),
  actor_id: z.string(),
  effective_at: z.string(),
  recorded_at: z.string(),
  details: z.record(z.string(), z.unknown()),
});
export type HoldEventOut = z.infer<typeof HoldEventOutSchema>;

export const SopMisOutSchema = z.object({
  tenant_id: z.string().uuid(),
  as_of: z.string(),
  proposed_count: z.number().int(),
  pending_second_approval_count: z.number().int(),
  active_amount_holds_count: z.number().int(),
  active_amount_held_paise: z.number().int(),
  active_account_holds_count: z.number().int(),
  under_review_count: z.number().int(),
  continued_reported_count: z.number().int(),
  lea_directed_count: z.number().int(),
  released_count: z.number().int(),
  auto_released_count: z.number().int(),
  open_breaches_count: z.number().int(),
});
export type SopMisOut = z.infer<typeof SopMisOutSchema>;

export const SopBreachOutSchema = z.object({
  id: z.string().uuid(),
  hold_id: z.string().uuid().nullable(),
  kind: z.string(),
  due_at: z.string(),
  detected_at: z.string(),
  lag_seconds: z.number().int(),
  details: z.record(z.string(), z.unknown()),
  resolved_at: z.string().nullable(),
});
export type SopBreachOut = z.infer<typeof SopBreachOutSchema>;

export const SopBreachListOutSchema = z.object({
  items: z.array(SopBreachOutSchema),
  next_cursor: z.string().nullable(),
  has_more: z.boolean(),
});
export type SopBreachListOut = z.infer<typeof SopBreachListOutSchema>;

export const EvidenceItemOutSchema = z.object({
  evidence_id: z.string(),
  kind: z.string(),
  summary: z.string(),
  data: z.record(z.string(), z.unknown()),
});
export type EvidenceItemOut = z.infer<typeof EvidenceItemOutSchema>;

export const EvidenceBundleOutSchema = z.object({
  case_id: z.string().uuid(),
  case_number: z.string(),
  generated_at: z.string(),
  items: z.array(EvidenceItemOutSchema),
});
export type EvidenceBundleOut = z.infer<typeof EvidenceBundleOutSchema>;

export const AiDraftOutSchema = z.object({
  id: z.string().uuid(),
  case_id: z.string().uuid(),
  kind: z.string(),
  language: z.string(),
  content: z.record(z.string(), z.unknown()),
  model: z.string(),
  prompt_version: z.string(),
  status: z.string(),
  created_by: z.string(),
  reviewed_by: z.string().uuid().nullable().optional(),
  reviewed_at: z.string().nullable().optional(),
  review_comment: z.string().nullable().optional(),
  created_at: z.string(),
});
export type AiDraftOut = z.infer<typeof AiDraftOutSchema>;

export const StrReportOutSchema = z.object({
  id: z.string().uuid(),
  case_id: z.string().uuid(),
  status: z.string(),
  payload: z.record(z.string(), z.unknown()),
  created_by: z.string().uuid(),
  approved_by: z.string().uuid().nullable().optional(),
  filed_at: z.string().nullable().optional(),
  created_at: z.string(),
});
export type StrReportOut = z.infer<typeof StrReportOutSchema>;

export const NcrpReportOutSchema = z.object({
  id: z.string().uuid(),
  hold_id: z.string().uuid(),
  status: z.string(),
  payload: z.record(z.string(), z.unknown()),
  submitted_at: z.string().nullable().optional(),
  created_at: z.string(),
});
export type NcrpReportOut = z.infer<typeof NcrpReportOutSchema>;

export const AuditLogItemOutSchema = z.object({
  seq: z.number().int(),
  occurred_at: z.string(),
  actor_type: z.string(),
  actor_id: z.string(),
  action: z.string(),
  entity_type: z.string(),
  entity_id: z.string(),
  request_id: z.string().nullable().optional(),
  payload: z.record(z.string(), z.unknown()),
  prev_hash: z.string(),
  hash: z.string(),
});
export type AuditLogItemOut = z.infer<typeof AuditLogItemOutSchema>;

export const AuditListOutSchema = z.object({
  items: z.array(AuditLogItemOutSchema),
});
export type AuditListOut = z.infer<typeof AuditListOutSchema>;

export const AuditVerifyOutSchema = z.object({
  ok: z.boolean(),
  checked_count: z.number().int(),
  broken_at_seq: z.number().int().nullable().optional(),
  reason: z.string().nullable().optional(),
});
export type AuditVerifyOut = z.infer<typeof AuditVerifyOutSchema>;

export const ClusterSummaryOutSchema = z.object({
  cluster_id: z.string().uuid(),
  size: z.number().int(),
  confirmed_count: z.number().int(),
  risk_level: z.string(),
  computed_at: z.string(),
});
export type ClusterSummaryOut = z.infer<typeof ClusterSummaryOutSchema>;

export const ClustersListOutSchema = z.object({
  items: z.array(ClusterSummaryOutSchema),
  next_cursor: z.string().nullable().optional(),
  has_more: z.boolean(),
});
export type ClustersListOut = z.infer<typeof ClustersListOutSchema>;

export const ConsortiumIdentifierOutSchema = z.object({
  net_id: z.string(),
  key_id: z.string(),
  id_type: z.string(),
  risk_level: z.string(),
  score: z.union([z.string(), z.number()]),
  reporting_banks: z.number().int(),
  first_reported_at: z.string(),
  last_signal_at: z.string(),
  cluster_id: z.string().uuid().nullable().optional(),
});
export type ConsortiumIdentifierOut = z.infer<typeof ConsortiumIdentifierOutSchema>;

export const ClusterDetailOutSchema = z.object({
  cluster_id: z.string().uuid(),
  size: z.number().int(),
  confirmed_count: z.number().int(),
  risk_level: z.string(),
  computed_at: z.string(),
  members: z.array(ConsortiumIdentifierOutSchema),
});
export type ClusterDetailOut = z.infer<typeof ClusterDetailOutSchema>;

export const PolicyOutSchema = z.object({
  version: z.string(),
  content: z.record(z.string(), z.unknown()),
  content_hash: z.string(),
  status: z.string(),
  simulation: z.record(z.string(), z.unknown()).nullable().optional(),
  created_by: z.string().uuid(),
  approved_by: z.string().uuid().nullable().optional(),
  created_at: z.string(),
  activated_at: z.string().nullable().optional(),
});
export type PolicyOut = z.infer<typeof PolicyOutSchema>;

export const ModelOutSchema = z.object({
  id: z.string().uuid(),
  name: z.string(),
  version: z.string(),
  kind: z.string(),
  format: z.string(),
  artifact_uri: z.string().nullable().optional(),
  artifact_sha256: z.string().nullable().optional(),
  feature_schema_version: z.string(),
  metrics: z.record(z.string(), z.unknown()),
  status: z.string(),
  created_at: z.string(),
  promoted_at: z.string().nullable().optional(),
});
export type ModelOut = z.infer<typeof ModelOutSchema>;

export const MembershipResponseSchema = z.object({
  user_id: z.string().uuid(),
  role: z.string(),
  display_name: z.string(),
  active: z.boolean(),
});
export type MembershipResponse = z.infer<typeof MembershipResponseSchema>;

export const ApiClientResponseSchema = z.object({
  id: z.string().uuid(),
  tenant_id: z.string().uuid(),
  name: z.string(),
  key_prefix: z.string(),
  scopes: z.array(z.string()),
  allowed_ips: z.array(z.string()),
  status: z.string(),
  last_used_at: z.string().nullable().optional(),
  created_by: z.string().uuid(),
  created_at: z.string(),
  revoked_at: z.string().nullable().optional(),
});
export type ApiClientResponse = z.infer<typeof ApiClientResponseSchema>;

export const HealthReadySchema = z.object({
  status: z.string(),
  components: z.record(z.string(), z.unknown()).optional(),
  checks: z.record(z.string(), z.unknown()).optional(),
});
export type HealthReady = z.infer<typeof HealthReadySchema>;

export const AccountDirectoryOutSchema = z.object({
  id: z.string().uuid(),
  ifsc: z.string(),
  account_type: z.string(),
  status: z.string(),
  opened_at: z.string(),
  balance_paise: z.number().int(),
  mule_score: z.number().nullable().optional(),
  mule_model: z.string().nullable().optional(),
  top_reasons: z.array(z.string()),
});
export type AccountDirectoryOut = z.infer<typeof AccountDirectoryOutSchema>;

export const AccountListOutSchema = z.object({
  items: z.array(AccountDirectoryOutSchema),
  next_cursor: z.string().nullable().optional(),
  has_more: z.boolean(),
});
export type AccountListOut = z.infer<typeof AccountListOutSchema>;

export const DashboardSummaryOutSchema = z.object({
  open_alerts: z.number().int().nonnegative(),
  open_cases: z.number().int().nonnegative(),
  proposed_holds: z.number().int().nonnegative(),
  approved_holds: z.number().int().nonnegative(),
  review_decisions: z.number().int().nonnegative(),
  active_traces: z.number().int().nonnegative(),
  quarantined_evidence: z.number().int().nonnegative(),
  mode: z.string(),
});
export type DashboardSummaryOut = z.infer<typeof DashboardSummaryOutSchema>;

export const TraceListOutSchema = z.object({
  items: z.array(TraceOutSchema),
});
export type TraceListOut = z.infer<typeof TraceListOutSchema>;

export const AiDraftListOutSchema = z.object({
  items: z.array(AiDraftOutSchema),
});
export type AiDraftListOut = z.infer<typeof AiDraftListOutSchema>;

export const StrReportListOutSchema = z.object({
  items: z.array(StrReportOutSchema),
});
export type StrReportListOut = z.infer<typeof StrReportListOutSchema>;

export const NcrpReportListOutSchema = z.object({
  items: z.array(NcrpReportOutSchema),
});
export type NcrpReportListOut = z.infer<typeof NcrpReportListOutSchema>;

export const EvidenceFileOutSchema = z.object({
  id: z.string().uuid(),
  case_id: z.string().uuid(),
  filename: z.string(),
  detected_mime_type: z.string(),
  size_bytes: z.number().int().nonnegative(),
  sha256_hex: z.string(),
  quarantine_status: z.string(),
  scan_engine: z.string().nullable().optional(),
  scan_verdict: z.string().nullable().optional(),
  rejection_reason: z.string().nullable().optional(),
  uploaded_at: z.string(),
  scanned_at: z.string().nullable().optional(),
});
export type EvidenceFileOut = z.infer<typeof EvidenceFileOutSchema>;

export const EvidenceListOutSchema = z.object({
  items: z.array(EvidenceFileOutSchema),
});
export type EvidenceListOut = z.infer<typeof EvidenceListOutSchema>;

export const TenantMembershipOutSchema = z.object({
  tenant_id: z.string().uuid(),
  tenant_code: z.string(),
  tenant_kind: z.string(),
  roles: z.array(z.string()),
  display_name: z.string(),
});
export type TenantMembershipOut = z.infer<typeof TenantMembershipOutSchema>;

export const TenantSummaryOutSchema = z.object({
  id: z.string().uuid(),
  code: z.string(),
  name: z.string(),
  kind: z.string(),
  bank_code: z.string().nullable().optional(),
  demo_mode: z.boolean(),
});
export type TenantSummaryOut = z.infer<typeof TenantSummaryOutSchema>;
