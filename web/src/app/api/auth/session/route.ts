import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { z } from "zod";
import { verifySameOriginCsrf } from "@/lib/security/csrf";
import { ACCESS_COOKIE, TENANT_COOKIE, backendApiBaseUrl } from "@/lib/security/session-cookies";
import { MeResponseSchema } from "@/types/api/contracts";

const SessionPostSchema = z.object({
  access_token: z.string().min(10).max(8192),
  tenant_code: z.string().min(2).max(32).optional(),
});

const TenantPatchSchema = z.object({
  tenant_code: z.string().min(2).max(32),
});

function isHttpsRequest(request: NextRequest): boolean {
  const xfp = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim().toLowerCase();
  return request.nextUrl.protocol === "https:" || xfp === "https";
}

async function verifyWithBackend(token: string, tenantCode?: string | null) {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${token}`,
    Accept: "application/json",
  };
  if (tenantCode) {
    headers["X-Prahari-Tenant"] = tenantCode.toUpperCase();
  }
  return fetch(`${backendApiBaseUrl()}/v1/me`, {
    method: "GET",
    headers,
    cache: "no-store",
  });
}

export async function GET() {
  const cookieStore = await cookies();
  const token = cookieStore.get(ACCESS_COOKIE)?.value;
  const tenantCode = cookieStore.get(TENANT_COOKIE)?.value ?? null;

  if (!token) {
    return NextResponse.json({ authenticated: false }, { status: 200 });
  }

  try {
    const res = await verifyWithBackend(token, tenantCode);
    if (!res.ok) {
      return NextResponse.json({ authenticated: false }, { status: 200 });
    }
    const me = MeResponseSchema.parse(await res.json());
    // Never return raw access_token back to client JavaScript; API calls go through /api/proxy.
    return NextResponse.json({
      authenticated: true,
      tenant_code: tenantCode ?? me.tenant_code,
      me,
    });
  } catch {
    return NextResponse.json({ authenticated: false }, { status: 200 });
  }
}

export async function POST(request: NextRequest) {
  if (!verifySameOriginCsrf(request)) {
    return NextResponse.json({ detail: "CSRF origin validation failed" }, { status: 403 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON body" }, { status: 400 });
  }

  const parsed = SessionPostSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ detail: "Invalid credentials payload" }, { status: 422 });
  }

  const { access_token, tenant_code } = parsed.data;
  try {
    const backendRes = await verifyWithBackend(access_token, tenant_code);
    if (!backendRes.ok) {
      const errBody = await backendRes.json().catch(() => ({ detail: "Authentication rejected" }));
      return NextResponse.json(errBody, { status: backendRes.status });
    }
    const me = MeResponseSchema.parse(await backendRes.json());
    const resolvedTenant = tenant_code?.toUpperCase() ?? me.tenant_code;
    const response = NextResponse.json({
      authenticated: true,
      tenant_code: resolvedTenant,
      mfa_verified: me.aal === "aal2",
      me,
    });
    const secureCookie = process.env.NODE_ENV === "production" && isHttpsRequest(request);
    response.cookies.set(ACCESS_COOKIE, access_token, {
      httpOnly: true,
      sameSite: "lax",
      secure: secureCookie,
      path: "/",
      maxAge: 60 * 60 * 8,
    });
    response.cookies.set(TENANT_COOKIE, resolvedTenant, {
      httpOnly: true,
      sameSite: "lax",
      secure: secureCookie,
      path: "/",
      maxAge: 60 * 60 * 8,
    });
    return response;
  } catch {
    return NextResponse.json(
      { detail: "Unable to reach PRAHARI backend to verify session." },
      { status: 503 },
    );
  }
}

export async function PATCH(request: NextRequest) {
  if (!verifySameOriginCsrf(request)) {
    return NextResponse.json({ detail: "CSRF origin validation failed" }, { status: 403 });
  }

  const cookieStore = await cookies();
  const token = cookieStore.get(ACCESS_COOKIE)?.value;
  if (!token) {
    return NextResponse.json({ detail: "No active session" }, { status: 401 });
  }
  const parsed = TenantPatchSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) {
    return NextResponse.json({ detail: "Invalid tenant code" }, { status: 422 });
  }
  const nextTenant = parsed.data.tenant_code.toUpperCase();
  const backendRes = await verifyWithBackend(token, nextTenant);
  if (!backendRes.ok) {
    const errBody = await backendRes.json().catch(() => ({ detail: "Tenant switch rejected" }));
    return NextResponse.json(errBody, { status: backendRes.status });
  }
  const me = MeResponseSchema.parse(await backendRes.json());
  const response = NextResponse.json({
    authenticated: true,
    tenant_code: nextTenant,
    mfa_verified: me.aal === "aal2",
    me,
  });
  response.cookies.set(TENANT_COOKIE, nextTenant, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production" && isHttpsRequest(request),
    path: "/",
    maxAge: 60 * 60 * 8,
  });
  return response;
}

export async function DELETE(request: NextRequest) {
  if (!verifySameOriginCsrf(request)) {
    return NextResponse.json({ detail: "CSRF origin validation failed" }, { status: 403 });
  }

  const cookieStore = await cookies();
  const token = cookieStore.get(ACCESS_COOKIE)?.value;
  if (token) {
    try {
      await fetch(`${backendApiBaseUrl()}/v1/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
    } catch {
      // Proceed with clearing browser cookies even if backend revoke call fails temporarily.
    }
  }

  const response = NextResponse.json({ authenticated: false });
  response.cookies.delete(ACCESS_COOKIE);
  response.cookies.delete(TENANT_COOKIE);
  return response;
}
