import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_COOKIE, TENANT_COOKIE, backendApiBaseUrl } from "@/lib/security/session-cookies";
import { verifySameOriginCsrf } from "@/lib/security/csrf";
import { createSupabaseServerClient } from "@/lib/supabase/server";

const SAFE_SEGMENT_RE = /^[A-Za-z0-9._:\-]+$/;

function validateProxySegments(segments: string[], method: string): string | null {
  const isHealthReady =
    (method === "GET" || method === "HEAD") &&
    segments.length === 2 &&
    segments[0] === "health" &&
    segments[1] === "ready";
  if (!isHealthReady && (segments.length < 2 || segments[0] !== "v1")) {
    return null;
  }
  for (const seg of segments) {
    if (!seg || seg === "." || seg === ".." || !SAFE_SEGMENT_RE.test(seg)) {
      return null;
    }
  }
  return `/${segments.join("/")}`;
}

async function resolveServerToken(request: NextRequest): Promise<{ token: string | null; tenant: string | null }> {
  const cookieStore = await cookies();
  const cookieToken = cookieStore.get(ACCESS_COOKIE)?.value ?? null;
  const cookieTenant = cookieStore.get(TENANT_COOKIE)?.value ?? null;
  if (cookieToken) {
    return { token: cookieToken, tenant: cookieTenant };
  }
  const supabase = await createSupabaseServerClient();
  if (supabase) {
    const { data } = await supabase.auth.getSession();
    if (data.session?.access_token) {
      return {
        token: data.session.access_token,
        tenant: request.headers.get("x-prahari-tenant") ?? cookieTenant,
      };
    }
  }
  return { token: null, tenant: cookieTenant };
}

async function forwardProxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  const method = request.method.toUpperCase();
  if (method !== "GET" && method !== "HEAD" && !verifySameOriginCsrf(request)) {
    return NextResponse.json(
      {
        type: "urn:prahari:problem:forbidden",
        title: "Forbidden",
        status: 403,
        detail: "CSRF origin validation failed",
      },
      { status: 403 },
    );
  }

  const { path } = await context.params;
  const safePath = validateProxySegments(path, method);
  if (!safePath) {
    return NextResponse.json(
      {
        type: "urn:prahari:problem:validation_error",
        title: "Invalid API Proxy Path",
        status: 400,
        detail: "Proxy path must target an allowlisted /v1/* endpoint without traversal.",
      },
      { status: 400 },
    );
  }

  const { token, tenant } = await resolveServerToken(request);
  if (!token) {
    return NextResponse.json(
      {
        type: "urn:prahari:problem:unauthenticated",
        title: "Unauthorized",
        status: 401,
        detail: "Missing active operator session",
      },
      { status: 401 },
    );
  }

  const targetUrl = `${backendApiBaseUrl()}${safePath}${request.nextUrl.search}`;
  const fwdHeaders = new Headers();
  fwdHeaders.set("Authorization", `Bearer ${token}`);
  const effectiveTenant = request.headers.get("x-prahari-tenant") ?? tenant;
  if (effectiveTenant) {
    fwdHeaders.set("X-Prahari-Tenant", effectiveTenant);
  }
  for (const hdr of ["accept", "content-type", "idempotency-key", "x-request-id"]) {
    const val = request.headers.get(hdr);
    if (val) {
      fwdHeaders.set(hdr, val);
    }
  }

  const body = method === "GET" || method === "HEAD" ? undefined : await request.arrayBuffer();
  try {
    const upstream = await fetch(targetUrl, {
      method,
      headers: fwdHeaders,
      body,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(20_000),
    });

    const respHeaders = new Headers();
    for (const h of ["content-type", "content-disposition", "x-request-id", "retry-after", "idempotent-replayed"]) {
      const v = upstream.headers.get(h);
      if (v) respHeaders.set(h, v);
    }
    respHeaders.set("Cache-Control", "no-store");
    const respBody = await upstream.arrayBuffer();
    return new NextResponse(respBody, { status: upstream.status, headers: respHeaders });
  } catch {
    return NextResponse.json(
      {
        type: "urn:prahari:problem:dependency_unavailable",
        title: "Backend Unavailable",
        status: 503,
        detail: "Unable to reach PRAHARI backend API.",
      },
      { status: 503 },
    );
  }
}

export async function GET(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return forwardProxy(request, context);
}

export async function POST(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return forwardProxy(request, context);
}

export async function PUT(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return forwardProxy(request, context);
}

export async function DELETE(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  return forwardProxy(request, context);
}
