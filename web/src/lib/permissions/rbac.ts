export const PERMISSIONS = {
  ALERTS_READ: "alerts:read",
  CASES_READ: "cases:read",
  CASES_WRITE: "cases:write",
  CASES_ASSIGN: "cases:assign",
  PAYMENTS_READ: "payments:read",
  PAYMENTS_SCORE: "payments:score",
  PAYMENTS_OUTCOME: "payments:outcome",
  PAYMENTS_CUSTOMER: "payments:customer",
  PAYMENTS_REVIEW: "payments:review",
  CUSTOMERS_CONTROLS: "customers:controls",
  INGEST_WRITE: "ingest:write",
  HOLDS_READ: "holds:read",
  HOLDS_PROPOSE: "holds:propose",
  HOLDS_APPROVE: "holds:approve",
  HOLDS_RECORD: "holds:record",
  HOLDS_DECIDE: "holds:decide",
  GRAPH_READ: "graph:read",
  TRACES_READ: "traces:read",
  TRACES_ACT: "traces:act",
  COMPLAINTS_WRITE: "complaints:write",
  CONSORTIUM_SHARE: "consortium:share",
  CONSORTIUM_LOOKUP: "consortium:lookup",
  CONSORTIUM_OPERATE: "consortium:operate",
  INVESTIGATOR_READ_EVIDENCE: "investigator:read_evidence",
  INVESTIGATOR_WRITE_DRAFT: "investigator:write_draft",
  INVESTIGATOR_REVIEW_DRAFT: "investigator:review_draft",
  REPORTS_READ: "reports:read",
  REPORTS_EXPORT_STR: "reports:export_str",
  REPORTS_EXPORT_NCRP: "reports:export_ncrp",
  AUDIT_READ: "audit:read",
  ADMIN_USERS: "admin:users",
  ADMIN_API_CLIENTS: "admin:api_clients",
  ADMIN_POLICIES: "admin:policies",
  ADMIN_POLICIES_APPROVE: "admin:policies_approve",
  ADMIN_MODELS: "admin:models",
  ADMIN_RISK_FEEDS: "admin:risk_feeds",
  ADMIN_TENANTS: "admin:tenants",
  DEV_SCENARIOS: "dev:scenarios",
} as const;

export type Permission = (typeof PERMISSIONS)[keyof typeof PERMISSIONS];

export function hasPermission(
  grantedPermissions: readonly string[] | undefined,
  required: Permission | readonly Permission[],
): boolean {
  if (!grantedPermissions || grantedPermissions.length === 0) return false;
  const set = new Set(grantedPermissions);
  if (Array.isArray(required)) {
    return required.some((perm) => set.has(perm));
  }
  return set.has(required as string);
}

export function hasAllPermissions(
  grantedPermissions: readonly string[] | undefined,
  required: readonly Permission[],
): boolean {
  if (!grantedPermissions || grantedPermissions.length === 0) return false;
  const set = new Set(grantedPermissions);
  return required.every((perm) => set.has(perm));
}
