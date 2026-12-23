import { createElement } from "react";
import { render, screen } from "@testing-library/react";
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DataTable } from "@/components/shared/DataTable";
import { PrahariApiClient } from "@/lib/api/client";
import { buildCsp, newNonce } from "@/lib/security/csp";
import { verifySameOriginCsrf } from "@/lib/security/csrf";
import nextConfig from "../next.config";

const mockCookieMap = new Map<string, string>();

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => {
      const value = mockCookieMap.get(name);
      return value !== undefined ? { name, value } : undefined;
    },
  }),
}));

vi.mock("@/lib/supabase/server", () => ({
  createSupabaseServerClient: async () => null,
}));

const VALID_ME = {
  principal_id: "0194f1a0-0000-7000-8000-000000000001",
  kind: "USER",
  tenant_id: "0194f1a0-0000-7000-8000-000000000002",
  tenant_code: "PRBA",
  tenant_kind: "BANK",
  roles: ["ANALYST"],
  permissions: ["cases:read"],
  display_name: "Asha Analyst",
};

describe("Frontend & BFF Security Controls", () => {
  beforeEach(() => {
    mockCookieMap.clear();
    vi.restoreAllMocks();
  });

  it("enforces same-origin CSRF checks against Origin, Referer, and custom header", () => {
    const validOrigin = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: { host: "localhost:3000", origin: "http://localhost:3000" },
    });
    expect(verifySameOriginCsrf(validOrigin)).toBe(true);

    const evilOrigin = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: { host: "localhost:3000", origin: "https://attacker.example" },
    });
    expect(verifySameOriginCsrf(evilOrigin)).toBe(false);

    const validReferer = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: { host: "localhost:3000", referer: "http://localhost:3000/signin" },
    });
    expect(verifySameOriginCsrf(validReferer)).toBe(true);

    const barePost = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: { host: "localhost:3000" },
    });
    expect(verifySameOriginCsrf(barePost)).toBe(false);
  });

  it("never exposes access_token in /api/auth/session JSON and revokes on DELETE", async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify(VALID_ME), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);

    const { DELETE, GET, POST } = await import("@/app/api/auth/session/route");

    const evilPost = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: { host: "localhost:3000", origin: "https://evil.example", "content-type": "application/json" },
      body: JSON.stringify({ access_token: "secret-jwt-token-value" }),
    });
    expect((await POST(evilPost)).status).toBe(403);

    const goodPost = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: { host: "localhost:3000", origin: "http://localhost:3000", "content-type": "application/json" },
      body: JSON.stringify({ access_token: "secret-jwt-token-value", tenant_code: "PRBA" }),
    });
    const postRes = await POST(goodPost);
    expect(postRes.status).toBe(200);
    const postJson = (await postRes.json()) as Record<string, unknown>;
    expect(postJson.authenticated).toBe(true);
    expect(postJson.access_token).toBeUndefined();
    expect(postRes.cookies.get("prahari_access_token")?.value).toBe("secret-jwt-token-value");
    expect(postRes.cookies.get("prahari_access_token")?.httpOnly).toBe(true);

    mockCookieMap.set("prahari_access_token", "secret-jwt-token-value");
    mockCookieMap.set("prahari_tenant_code", "PRBA");
    const getRes = await GET();
    const getJson = (await getRes.json()) as Record<string, unknown>;
    expect(getJson.authenticated).toBe(true);
    expect(getJson.access_token).toBeUndefined();

    const delReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "DELETE",
      headers: { host: "localhost:3000", origin: "http://localhost:3000" },
    });
    const delRes = await DELETE(delReq);
    expect(delRes.status).toBe(200);
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringMatching(/\/v1\/auth\/logout$/),
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("blocks unauthenticated AI artifact reads and path traversal / CSRF on /api/proxy", async () => {
    const { GET: getArtifacts } = await import("@/app/api/ai-artifacts/route");
    const unauthArtifacts = await getArtifacts();
    expect(unauthArtifacts.status).toBe(401);

    const { GET: proxyGet, POST: proxyPost } = await import("@/app/api/proxy/[...path]/route");

    const traversalReq = new NextRequest("http://localhost:3000/api/proxy/v1/../internal/jobs/tick", {
      method: "GET",
      headers: { host: "localhost:3000" },
    });
    mockCookieMap.set("prahari_access_token", "secret-jwt-token-value");
    const traversalRes = await proxyGet(traversalReq, {
      params: Promise.resolve({ path: ["v1", "..", "internal", "jobs", "tick"] }),
    });
    expect(traversalRes.status).toBe(400);

    const csrfReq = new NextRequest("http://localhost:3000/api/proxy/v1/cases", {
      method: "POST",
      headers: { host: "localhost:3000", origin: "https://evil.example" },
    });
    const csrfRes = await proxyPost(csrfReq, {
      params: Promise.resolve({ path: ["v1", "cases"] }),
    });
    expect(csrfRes.status).toBe(403);
  });

  it("uses same-origin cookies and omits Authorization header in cookie proxy client mode", async () => {
    const fetchMock = vi.fn(async (_url: string | URL | Request, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      expect(init?.credentials).toBe("same-origin");
      expect(headers.get("Authorization")).toBeNull();
      expect(headers.get("X-Prahari-CSRF")).toBe("1");
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const client = new PrahariApiClient({
      baseUrl: "/api/proxy",
      useCookieProxy: true,
      getToken: () => null,
      getTenantCode: () => "PRBA",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    await client.post("/v1/cases/123/notes", { body: "test" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("renders untrusted XSS payloads harmlessly as escaped text and exports strict CSP headers", async () => {
    const xssPayload = '<img src=x onerror=alert(1)><script>alert("xss")</script>';
    const { container } = render(
      createElement(DataTable<{ id: string; note: string }>, {
        data: [{ id: "1", note: xssPayload }],
        columns: [{ accessorKey: "note", header: "Untrusted Note" }],
      }),
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(xssPayload)).toBeInTheDocument();

    const hdrRules = await nextConfig.headers?.();
    const firstRule = hdrRules?.[0];
    expect(firstRule).toBeDefined();
    if (!firstRule) return;
    const hdrMap = new Map(firstRule.headers.map((h) => [h.key, h.value]));
    expect(hdrMap.get("X-Frame-Options")).toBe("DENY");
    expect(hdrMap.get("X-Content-Type-Options")).toBe("nosniff");
    // CSP is per-request (src/proxy.ts), never a static header that could weaken it.
    expect(hdrMap.has("Content-Security-Policy")).toBe(false);

    const prodCsp = buildCsp({
      nonce: "abc123",
      isDev: false,
      apiOrigin: "https://api.example.test",
    });
    const scriptSrc = prodCsp.split("; ").find((d) => d.startsWith("script-src")) ?? "";
    expect(scriptSrc).toBe("script-src 'self' 'nonce-abc123' 'strict-dynamic'");
    expect(scriptSrc).not.toContain("unsafe-inline");
    expect(scriptSrc).not.toContain("unsafe-eval");
    expect(prodCsp).toContain("frame-ancestors 'none'");
    expect(prodCsp).toContain("object-src 'none'");
    expect(prodCsp).toContain("connect-src 'self' https://api.example.test");
    expect(prodCsp).not.toContain("supabase");
    expect(newNonce()).not.toBe(newNonce());
  });

  it("proxy attaches a fresh nonce CSP to pages and to dashboard sign-in redirects", async () => {
    const { proxy } = await import("@/proxy");
    const page = await proxy(new NextRequest("http://localhost:3000/signin"));
    const csp1 = page.headers.get("Content-Security-Policy") ?? "";
    expect(csp1).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    const redirect = await proxy(new NextRequest("http://localhost:3000/dashboard/cases"));
    expect(redirect.status).toBe(307);
    expect(redirect.headers.get("location")).toContain("/signin?next=%2Fdashboard%2Fcases");
    const csp2 = redirect.headers.get("Content-Security-Policy") ?? "";
    expect(csp2).toContain("'strict-dynamic'");
    expect(csp2).not.toBe(csp1);
  });
});
