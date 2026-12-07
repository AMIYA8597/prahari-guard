import { describe, expect, it, vi } from "vitest";
import { z } from "zod";
import { PrahariApiClient } from "@/lib/api/client";
import { ApiProblemError } from "@/lib/api/errors";

describe("PrahariApiClient", () => {
  it("attaches Bearer JWT, X-Prahari-Tenant, X-Request-Id, and Idempotency-Key", async () => {
    const fetchMock = vi.fn(async (_url: string | URL | Request, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      expect(headers.get("Authorization")).toBe("Bearer test-jwt-token");
      expect(headers.get("X-Prahari-Tenant")).toBe("PRBA");
      expect(headers.get("X-Request-Id")).toBeTruthy();
      expect(headers.get("Idempotency-Key")).toBeTruthy();
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const client = new PrahariApiClient({
      baseUrl: "http://127.0.0.1:8000",
      getToken: () => "test-jwt-token",
      getTenantCode: () => "PRBA",
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    const res = await client.post("/v1/cases/123/notes", { body: "note" }, { schema: z.object({ ok: z.boolean() }) });
    expect(res.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("invokes onUnauthorized on 401 and parses RFC 9457 problem+json", async () => {
    const onUnauthorized = vi.fn();
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          type: "urn:prahari:problem:unauthenticated",
          title: "Unauthenticated",
          status: 401,
          detail: "Expired JWT",
          instance: "req-1",
        }),
        { status: 401, headers: { "Content-Type": "application/problem+json", "X-Request-Id": "req-1" } },
      ),
    );

    const client = new PrahariApiClient({
      baseUrl: "http://127.0.0.1:8000",
      getToken: () => "expired",
      onUnauthorized,
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    await expect(client.get("/v1/me")).rejects.toMatchObject({
      status: 401,
      code: "unauthenticated",
      detail: "Expired JWT",
      requestId: "req-1",
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("parses 403, 409, 422 validation errors, and 429 Retry-After", async () => {
    const responses = [
      new Response(
        JSON.stringify({ type: "urn:prahari:problem:forbidden", title: "Forbidden", status: 403, detail: "No perm" }),
        { status: 403 },
      ),
      new Response(
        JSON.stringify({ type: "urn:prahari:problem:conflict", title: "Conflict", status: 409, detail: "Stale version" }),
        { status: 409 },
      ),
      new Response(
        JSON.stringify({
          type: "urn:prahari:problem:validation_error",
          title: "Validation Error",
          status: 422,
          detail: "Bad input",
          errors: [{ loc: ["body", "reason"], msg: "too short", type: "string_too_short" }],
        }),
        { status: 422 },
      ),
      new Response(
        JSON.stringify({ type: "urn:prahari:problem:rate_limited", title: "Too Many Requests", status: 429, detail: "Slow down" }),
        { status: 429, headers: { "Retry-After": "12" } },
      ),
    ];

    let idx = 0;
    const client = new PrahariApiClient({
      baseUrl: "http://127.0.0.1:8000",
      getToken: () => "jwt",
      fetchImpl: (async () => responses[idx++]!) as unknown as typeof fetch,
    });

    await expect(client.get("/v1/holds")).rejects.toMatchObject({ status: 403, isForbidden: true });
    await expect(client.post("/v1/holds/1:approve", {})).rejects.toMatchObject({ status: 409, isConflict: true });
    await expect(client.post("/v1/holds", {})).rejects.toMatchObject({
      status: 422,
      isValidation: true,
      fieldErrors: [{ loc: ["body", "reason"], msg: "too short", type: "string_too_short" }],
    });
    await expect(client.get("/v1/alerts")).rejects.toMatchObject({
      status: 429,
      isRateLimited: true,
      retryAfterSeconds: 12,
    });
  });

  it("handles AbortSignal, timeout, network error, and schema mismatch", async () => {
    const abortCtrl = new AbortController();
    abortCtrl.abort(new DOMException("Cancelled", "AbortError"));

    const abortClient = new PrahariApiClient({
      baseUrl: "http://127.0.0.1:8000",
      getToken: () => "jwt",
      fetchImpl: (async (_u: string | URL | Request, init?: RequestInit) => {
        if (init?.signal?.aborted) throw new DOMException("Aborted", "AbortError");
        return new Response("{}");
      }) as unknown as typeof fetch,
    });
    await expect(abortClient.get("/v1/alerts", { signal: abortCtrl.signal })).rejects.toBeInstanceOf(ApiProblemError);

    const netClient = new PrahariApiClient({
      baseUrl: "http://127.0.0.1:8000",
      getToken: () => "jwt",
      fetchImpl: (async () => {
        throw new Error("ECONNREFUSED");
      }) as unknown as typeof fetch,
    });
    await expect(netClient.get("/v1/alerts", { retries: 0 })).rejects.toMatchObject({ status: 503, code: "network_error" });

    const badSchemaClient = new PrahariApiClient({
      baseUrl: "http://127.0.0.1:8000",
      getToken: () => "jwt",
      fetchImpl: (async () => new Response(JSON.stringify({ wrong: 1 }), { status: 200 })) as unknown as typeof fetch,
    });
    await expect(
      badSchemaClient.get("/v1/me", { schema: z.object({ tenant_code: z.string() }) }),
    ).rejects.toMatchObject({ code: "response_schema_mismatch" });
  });
});
