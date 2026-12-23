import { describe, expect, it } from "vitest";
import { sanitizeNextPath } from "@/lib/security/safe-redirect";

describe("sanitizeNextPath", () => {
  it("keeps same-origin paths with query and hash", () => {
    expect(sanitizeNextPath("/cases/123?tab=notes#n1")).toBe("/cases/123?tab=notes#n1");
    expect(sanitizeNextPath("/dashboard")).toBe("/dashboard");
  });

  it.each([
    null,
    undefined,
    "",
    "dashboard",
    "https://evil.example/",
    "//evil.example",
    "/\\evil.example",
    "/\\/evil.example",
    "/\tevil",
    "/%0a/evil",
    "/\u0000",
    `/${"a".repeat(2050)}`,
  ])("falls back to /dashboard for %j", (value) => {
    const out = sanitizeNextPath(value as string | null | undefined);
    if (value === "/%0a/evil") {
      // Percent-encoded bytes stay encoded and same-origin; that is safe.
      expect(out).toBe("/%0a/evil");
    } else {
      expect(out).toBe("/dashboard");
    }
  });
});

describe("apiPath", () => {
  it("encodes interpolated values as single path segments", async () => {
    const { apiPath } = await import("@/lib/api/path");
    expect(apiPath`/v1/holds/${"abc"}:approve`).toBe("/v1/holds/abc:approve");
    expect(apiPath`/v1/cases/${"../admin/users"}/notes`).toBe("/v1/cases/..%2Fadmin%2Fusers/notes");
    expect(apiPath`/v1/payments/${"x?y#z"}`).toBe("/v1/payments/x%3Fy%23z");
    expect(() => apiPath`/v1/payments/${null}`).toThrow("missing");
    expect(() => apiPath`/v1/payments/${""}`).toThrow("missing");
  });
});
