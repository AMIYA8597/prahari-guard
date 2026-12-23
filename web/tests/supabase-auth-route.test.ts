import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { hardenSupabaseCookie } from "@/lib/supabase/cookies";

// A stand-in Supabase server client: records calls, returns a session-bearing result like the
// real SDK would. The route must never echo any token back to the browser.
const sb = vi.hoisted(() => ({
  configured: true,
  calls: [] as string[],
  aal: { currentLevel: "aal1", nextLevel: "aal1" },
}));

vi.mock("@/lib/supabase/server", () => ({
  createSupabaseServerClient: async () =>
    sb.configured
      ? {
          auth: {
            signInWithPassword: async () => {
              sb.calls.push("signInWithPassword");
              return {
                data: { session: { access_token: "secret-access-token", refresh_token: "secret-refresh" } },
                error: null,
              };
            },
            signOut: async () => {
              sb.calls.push("signOut");
              return { error: null };
            },
            verifyOtp: async () => ({ error: { message: "Token has expired" } }),
            mfa: {
              getAuthenticatorAssuranceLevel: async () => ({ data: sb.aal }),
            },
          },
        }
      : null,
}));

const { POST } = await import("@/app/api/auth/supabase/route");

function req(body: unknown, origin = "http://localhost:3000") {
  return new NextRequest("http://localhost:3000/api/auth/supabase", {
    method: "POST",
    headers: { "content-type": "application/json", host: "localhost:3000", origin },
    body: JSON.stringify(body),
  });
}

beforeEach(() => {
  sb.configured = true;
  sb.calls = [];
  sb.aal = { currentLevel: "aal1", nextLevel: "aal1" };
});

describe("/api/auth/supabase (server-side Supabase Auth)", () => {
  it("rejects cross-origin requests before touching Supabase", async () => {
    const res = await POST(req({ action: "signout" }, "https://evil.example"));
    expect(res.status).toBe(403);
    expect(sb.calls).toEqual([]);
  });

  it("rejects unknown actions and malformed input", async () => {
    expect((await POST(req({ action: "steal_tokens" }))).status).toBe(422);
    expect((await POST(req({ action: "mfa_verify", code: "12ab56" }))).status).toBe(422);
  });

  it("signs in server-side and never returns a token to the browser", async () => {
    const res = await POST(req({ action: "password", email: "analyst@prba.example", password: "pw" })); // pragma: allowlist secret
    expect(res.status).toBe(200);
    const text = await res.text();
    expect(JSON.parse(text)).toEqual({ ok: true, mfa_required: false });
    expect(text).not.toContain("secret-access-token");
    expect(text).not.toContain("secret-refresh");
  });

  it("reports when the account still needs the TOTP step", async () => {
    sb.aal = { currentLevel: "aal1", nextLevel: "aal2" };
    const res = await POST(req({ action: "password", email: "analyst@prba.example", password: "pw" })); // pragma: allowlist secret
    expect(await res.json()).toEqual({ ok: true, mfa_required: true });
  });

  it("surfaces Supabase errors without leaking internals", async () => {
    const res = await POST(req({ action: "invite_verify", token_hash: "abcdefgh12345" }));
    expect(res.status).toBe(400);
    expect(await res.json()).toEqual({ detail: "Token has expired" });
  });

  it("returns 503 when Supabase Auth is not configured", async () => {
    sb.configured = false;
    expect((await POST(req({ action: "signout" }))).status).toBe(503);
  });
});

describe("hardenSupabaseCookie", () => {
  it("forces HttpOnly and SameSite=Lax whatever the SDK asks for", () => {
    const out = hardenSupabaseCookie({ httpOnly: false, sameSite: "none", path: "/x", maxAge: 60 });
    expect(out).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/x", maxAge: 60 });
    expect(hardenSupabaseCookie(undefined)).toMatchObject({ httpOnly: true, path: "/" });
  });
});
