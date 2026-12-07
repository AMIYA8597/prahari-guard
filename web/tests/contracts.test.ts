import { describe, expect, it } from "vitest";
import {
  AccountListOutSchema,
  AiDraftListOutSchema,
  DashboardSummaryOutSchema,
  EvidenceFileOutSchema,
  EvidenceListOutSchema,
  HealthReadySchema,
  NcrpReportListOutSchema,
  StrReportListOutSchema,
  TenantMembershipOutSchema,
  TenantSummaryOutSchema,
  TraceListOutSchema,
} from "../src/types/api/contracts";

const SAMPLE_UUID = "01930000-0000-7000-8000-000000000011";
const SAMPLE_TS = "2026-12-05T10:00:00Z";

describe("Frontend-Backend OpenAPI contract validation", () => {
  it("validates HealthReadySchema against both components and legacy checks shapes", () => {
    expect(
      HealthReadySchema.parse({
        status: "ready",
        components: { db: "ok", redis: "ok" },
      }),
    ).toEqual({
      status: "ready",
      components: { db: "ok", redis: "ok" },
    });

    expect(HealthReadySchema.parse({ status: "ok", checks: { db: true } }).status).toBe("ok");
  });

  it("validates DashboardSummaryOutSchema, AccountListOutSchema, and EvidenceListOutSchema", () => {
    const dash = DashboardSummaryOutSchema.parse({
      open_alerts: 3,
      open_cases: 2,
      proposed_holds: 1,
      approved_holds: 1,
      review_decisions: 4,
      active_traces: 1,
      quarantined_evidence: 1,
      mode: "simulated",
    });
    expect(dash.open_alerts).toBe(3);

    const accts = AccountListOutSchema.parse({
      items: [
        {
          id: SAMPLE_UUID,
          ifsc: "PRBA0000101",
          account_type: "SAVINGS",
          status: "ACTIVE",
          opened_at: SAMPLE_TS,
          balance_paise: 125000,
          mule_score: 0.91,
          mule_model: "mule-hybrid-v1",
          top_reasons: ["HIGH_PASS_THROUGH"],
        },
      ],
      next_cursor: null,
      has_more: false,
    });
    expect(accts.items[0]?.balance_paise).toBe(125000);

    const evList = EvidenceListOutSchema.parse({
      items: [
        {
          id: SAMPLE_UUID,
          case_id: SAMPLE_UUID,
          filename: "statement.pdf",
          detected_mime_type: "application/pdf",
          size_bytes: 2048,
          sha256_hex: "a".repeat(64),
          quarantine_status: "QUARANTINED",
          scan_engine: null,
          scan_verdict: null,
          rejection_reason: null,
          uploaded_at: SAMPLE_TS,
          scanned_at: null,
        },
      ],
    });
    expect(evList.items[0]?.quarantine_status).toBe("QUARANTINED");
  });

  it("validates Tenant, TraceList, AiDraftList, and Report list contracts", () => {
    expect(
      TenantMembershipOutSchema.parse({
        tenant_id: SAMPLE_UUID,
        tenant_code: "PRBA",
        tenant_kind: "BANK",
        roles: ["ANALYST"],
        display_name: "Aarav Analyst",
      }).tenant_code,
    ).toBe("PRBA");

    expect(
      TenantSummaryOutSchema.parse({
        id: SAMPLE_UUID,
        code: "PRBA",
        name: "Pragati Rashtriya Bank (Synthetic)",
        kind: "BANK",
        bank_code: "PRBA",
        demo_mode: true,
      }).demo_mode,
    ).toBe(true);

    expect(TraceListOutSchema.parse({ items: [] }).items).toEqual([]);
    expect(AiDraftListOutSchema.parse({ items: [] }).items).toEqual([]);
    expect(StrReportListOutSchema.parse({ items: [] }).items).toEqual([]);
    expect(NcrpReportListOutSchema.parse({ items: [] }).items).toEqual([]);
  });

  it("rejects malformed UUIDs, negative integer counts/paise, and missing required fields", () => {
    expect(() =>
      EvidenceFileOutSchema.parse({
        id: "not-a-uuid",
        case_id: SAMPLE_UUID,
        filename: "x.pdf",
        detected_mime_type: "application/pdf",
        size_bytes: 100,
        sha256_hex: "abc",
        quarantine_status: "CLEAN",
        uploaded_at: SAMPLE_TS,
      }),
    ).toThrow();

    expect(() =>
      DashboardSummaryOutSchema.parse({
        open_alerts: -1,
        open_cases: 0,
        proposed_holds: 0,
        approved_holds: 0,
        review_decisions: 0,
        active_traces: 0,
        quarantined_evidence: 0,
        mode: "simulated",
      }),
    ).toThrow();

    expect(() =>
      AccountListOutSchema.parse({
        items: [{ id: SAMPLE_UUID, ifsc: "PRBA0000101" }],
        has_more: false,
      }),
    ).toThrow();
  });
});
