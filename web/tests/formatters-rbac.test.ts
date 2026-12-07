import { describe, expect, it } from "vitest";
import { describeDeadline } from "@/lib/formatters/dates";
import { formatPaiseToInr } from "@/lib/formatters/money";
import { resolveRiskBand } from "@/lib/constants/risk";
import { hasAllPermissions, hasPermission, PERMISSIONS } from "@/lib/permissions/rbac";

describe("Formatters and RBAC helpers", () => {
  it("formats paise to INR using Indian digit grouping", () => {
    expect(formatPaiseToInr(48_000_000)).toBe("₹4,80,000.00");
    expect(formatPaiseToInr(48_000_000, true)).toBe("₹4,80,000");
    expect(formatPaiseToInr(1050)).toBe("₹10.50");
    expect(formatPaiseToInr(null)).toBe("—");
  });

  it("never maps unavailable or missing scores to LOW risk", () => {
    expect(resolveRiskBand(0.0, undefined, "UNAVAILABLE")).toBe("UNKNOWN");
    expect(resolveRiskBand(null, undefined, "AVAILABLE")).toBe("UNKNOWN");
    expect(resolveRiskBand(0.1, undefined, "INVALID")).toBe("UNKNOWN");
    expect(resolveRiskBand(0.9, undefined, "AVAILABLE")).toBe("CRITICAL");
    expect(resolveRiskBand(0.1, undefined, "AVAILABLE")).toBe("LOW");
  });

  it("evaluates overdue and upcoming deadlines accurately", () => {
    const now = Date.parse("2026-12-05T10:00:00Z");
    const past = describeDeadline("2026-12-05T08:00:00Z", now);
    expect(past.overdue).toBe(true);
    expect(past.label).toContain("Overdue");

    const soon = describeDeadline("2026-12-05T12:00:00Z", now);
    expect(soon.overdue).toBe(false);
    expect(soon.urgent).toBe(true);
  });

  it("enforces fine-grained RBAC checks", () => {
    const analystPerms = [PERMISSIONS.ALERTS_READ, PERMISSIONS.CASES_WRITE];
    expect(hasPermission(analystPerms, PERMISSIONS.ALERTS_READ)).toBe(true);
    expect(hasPermission(analystPerms, PERMISSIONS.HOLDS_APPROVE)).toBe(false);
    expect(hasAllPermissions(analystPerms, [PERMISSIONS.ALERTS_READ, PERMISSIONS.CASES_WRITE])).toBe(true);
    expect(hasAllPermissions(analystPerms, [PERMISSIONS.ALERTS_READ, PERMISSIONS.HOLDS_APPROVE])).toBe(false);
  });
});
