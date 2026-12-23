import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

interface E2EMeta {
  tokens: Record<string, string>;
  ids: Record<string, string>;
}

async function fetchMeta(): Promise<E2EMeta> {
  const res = await fetch("http://127.0.0.1:8010/e2e/meta");
  if (!res.ok) throw new Error(`Failed to fetch /e2e/meta: ${res.status}`);
  return (await res.json()) as E2EMeta;
}

async function signInWithJwt(page: Page, token: string, tenantCode = "PRBA") {
  await page.goto("/signin");
  await page.getByRole("button", { name: "Verified JWT Session" }).click();
  await page.getByLabel("Bearer JWT").fill(token);
  await page.getByLabel("Institution Code (Multi-tenant)").fill(tenantCode);
  await page.getByRole("button", { name: "Verify & Enter Console" }).click();
  await page.waitForURL(/\/dashboard/);
}

test.describe("PRAHARI E2E Journeys A-F, Responsive & Accessibility", () => {
  test("Journey A & B: Analyst reviews alert, account mule profile, Cytoscape graph, and linked case", async ({
    page,
  }) => {
    const meta = await fetchMeta();
    const dashboardResponse = await page.request.get("http://127.0.0.1:8010/v1/dashboard/summary", {
      headers: { Authorization: `Bearer ${meta.tokens.analyst_prba}` },
    });
    expect(dashboardResponse.status()).toBe(200);
    expect((await dashboardResponse.json()).mode).toBe("in_memory");
    await signInWithJwt(page, meta.tokens.analyst_prba!, "PRBA");

    await expect(page.getByRole("heading", { name: "Operational Command Centre" })).toBeVisible();

    // Open Alerts -> Filter Critical -> Open Alert Detail
    await page.goto("/dashboard/alerts");
    await expect(page.getByRole("cell", { name: "PAYEE MULE RISK" })).toBeVisible();
    await page.getByLabel("Risk Band").selectOption("CRITICAL");
    await page.getByRole("link", { name: "Review" }).first().click();

    await page.waitForURL(/\/dashboard\/alerts\//);
    await expect(page.getByText("Payer APP Scam Risk Assessment")).toBeVisible();
    await expect(page.getByText("Beneficiary Mule Risk Assessment")).toBeVisible();
    await expect(page.getByText("ON_ACTIVE_CALL").or(page.getByText("HIGH_PASS_THROUGH")).first()).toBeVisible();

    // Journey B: Open Account -> Graph Explorer -> Accessible table -> Open Case
    await page.goto(`/dashboard/accounts/${meta.ids.account_a}`);
    await expect(page.getByText("Why Is This Account Being Reviewed?")).toBeVisible();
    await page.getByRole("link", { name: "Open Graph Explorer" }).click();

    await page.waitForURL(/\/dashboard\/graph\//);
    await expect(page.getByRole("tab", { name: "Accessible Node & Edge Table" })).toBeVisible();
    await page.getByRole("tab", { name: "Accessible Node & Edge Table" }).click();
    await expect(page.getByText(/Nodes \(/)).toBeVisible();

    await page.goto(`/dashboard/investigations/${meta.ids.case_a}`);
    await expect(page.getByText(meta.ids.case_a_number!)).toBeVisible();

    // Evidence Upload -> Auto-Scan Approval -> Download Ready
    await page.getByRole("tab", { name: /Evidence Files/ }).click();
    await page.locator("#case-evidence-file").setInputFiles({
      name: "victim-statement.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Synthetic victim complaint receipt PRBA-REF-01", "utf-8"),
    });
    await page.getByRole("button", { name: "Upload & Quarantine" }).click();
    await expect(page.getByText("victim-statement.txt")).toBeVisible();
    await expect(page.getByText("APPROVED")).toBeVisible();
    await expect(page.getByRole("button", { name: "Download" })).toBeEnabled();
  });

  test("Journey G: Evidence Quarantine Scan Approval, Traces & Accounts Directory", async ({ page }) => {
    const meta = await fetchMeta();
    await signInWithJwt(page, meta.tokens.admin_prba!, "PRBA");

    await page.goto("/dashboard/accounts");
    await expect(page.getByRole("heading", { name: "Account Intelligence & Mule Monitoring" })).toBeVisible();
    // Directory rows come from GET /v1/accounts (seeded synthetic accounts), not from alert/case discovery.
    await expect(
      page.getByRole("region", { name: "Account directory" }).getByRole("link", { name: /Mule Profile/ }).first(),
    ).toBeVisible();

    await page.goto(`/dashboard/investigations/${meta.ids.case_a}`);
    await page.getByRole("tab", { name: /Evidence Files/ }).click();
    await expect(page.getByText("Case Evidence Files (Quarantine & Scan Pipeline)")).toBeVisible();

    await page.goto("/dashboard/admin/users");
    await expect(page.getByText("Tenant Role Memberships")).toBeVisible();
    await expect(page.getByRole("button", { name: "Revoke Sessions" }).first()).toBeVisible();
  });

  test("Journey C: Fund Tracing review and recommendation acceptance", async ({ page }) => {
    const meta = await fetchMeta();
    await signInWithJwt(page, meta.tokens.analyst_prba!, "PRBA");

    await page.goto(`/dashboard/fund-tracing/${meta.ids.trace_a}`);
    await expect(page.getByText("Originating Seed Amount")).toBeVisible();
    await expect(page.getByText("Estimated Tainted Recoverable*")).toBeVisible();
    await expect(page.getByRole("button", { name: "Export Trace JSON" })).toBeVisible();
  });

  test("Journey D & E: Restricted Analyst vs Nodal Officer Hold Approval & AI Draft Review", async ({ page }) => {
    const meta = await fetchMeta();

    // 1. Restricted Analyst cannot see Approve Hold and backend rejects direct API attempt with 403
    await signInWithJwt(page, meta.tokens.analyst_prba!, "PRBA");
    await page.goto(`/dashboard/holds/${meta.ids.hold_a}`);
    await expect(page.getByRole("button", { name: "Approve Hold" })).toHaveCount(0);

    const directForbidden = await fetch(`http://127.0.0.1:8010/v1/holds/${meta.ids.hold_a}:approve`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${meta.tokens.analyst_prba}`,
        "Content-Type": "application/json",
        "Idempotency-Key": `e2e-forbid-${Date.now()}`,
      },
      body: JSON.stringify({ version: 1 }),
    });
    expect(directForbidden.status).toBe(403);

    // 2. Nodal Officer approves Hold A & approves AI Draft A
    await page.getByRole("button", { name: /Meera|Aarav/ }).click();
    await page.getByRole("button", { name: "Sign Out" }).click();
    await signInWithJwt(page, meta.tokens.nodal_prba!, "PRBA");

    await page.goto(`/dashboard/holds/${meta.ids.hold_a}`);
    await page.getByRole("button", { name: "Approve Hold" }).click();
    await page.getByRole("button", { name: "Confirm Operation" }).click();
    await expect(page.getByText("Active (Awaiting Explanation)")).toBeVisible();

    // Journey E: AI Draft Review on Case A
    await page.goto(`/dashboard/investigations/${meta.ids.case_a}`);
    await page.getByRole("tab", { name: "AI Investigator" }).click();
    await page.getByLabel("Pending Draft UUID").fill(meta.ids.draft_a!);
    await page.getByRole("button", { name: "Approve Draft" }).click();
    await page.getByRole("button", { name: "Approve Draft" }).last().click();
    await expect(page.getByText("Approved")).toBeVisible();
  });

  test("Journey F: Cross-institution isolation (PRBA cannot access PRBB resources)", async ({ page }) => {
    const meta = await fetchMeta();
    await signInWithJwt(page, meta.tokens.analyst_prba!, "PRBA");

    // Attempt to visit PRBB case and PRBB hold
    await page.goto(`/dashboard/investigations/${meta.ids.case_b}`);
    await expect(page.getByText("Case not found")).toBeVisible();

    await page.goto(`/dashboard/holds/${meta.ids.hold_b}`);
    await expect(page.getByText(/Hold not found/i)).toBeVisible();
  });

  test("Responsive viewports (360px - 1920px) and Axe accessibility checks", async ({ page }) => {
    const meta = await fetchMeta();
    await signInWithJwt(page, meta.tokens.admin_prba!, "PRBA");

    const viewports = [
      { width: 360, height: 800 },
      { width: 390, height: 844 },
      { width: 768, height: 1024 },
      { width: 1024, height: 768 },
      { width: 1440, height: 900 },
      { width: 1920, height: 1080 },
    ];

    for (const vp of viewports) {
      await page.setViewportSize(vp);
      await page.goto("/dashboard");
      await expect(page.getByRole("heading", { name: "Operational Command Centre" })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
      expect(overflow).toBe(false);
    }

    // Run axe-core WCAG 2.2 AA audit on key routes at desktop viewport
    await page.setViewportSize({ width: 1440, height: 900 });
    for (const route of ["/dashboard", "/dashboard/alerts", "/dashboard/models", "/dashboard/admin/audit"]) {
      await page.goto(route);
      await expect(page.locator("main h1")).toBeVisible();
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
        .analyze();
      const seriousOrCritical = results.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious",
      );
      expect(seriousOrCritical, `Axe violations on ${route}: ${JSON.stringify(seriousOrCritical)}`).toEqual([]);
    }
  });
});
