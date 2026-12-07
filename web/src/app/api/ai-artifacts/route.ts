import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { loadAiArtifacts } from "@/lib/artifacts/load-ai-reports";
import { ACCESS_COOKIE, TENANT_COOKIE, backendApiBaseUrl } from "@/lib/security/session-cookies";
import { createSupabaseServerClient } from "@/lib/supabase/server";

async function hasAuthenticatedSession(): Promise<boolean> {
  const cookieStore = await cookies();
  let token = cookieStore.get(ACCESS_COOKIE)?.value ?? null;
  const tenant = cookieStore.get(TENANT_COOKIE)?.value ?? null;

  if (!token) {
    const supabase = await createSupabaseServerClient();
    if (supabase) {
      const { data } = await supabase.auth.getSession();
      token = data.session?.access_token ?? null;
    }
  }
  if (!token) {
    return false;
  }

  try {
    const headers: Record<string, string> = {
      Authorization: `Bearer ${token}`,
      Accept: "application/json",
    };
    if (tenant) {
      headers["X-Prahari-Tenant"] = tenant.toUpperCase();
    }
    const res = await fetch(`${backendApiBaseUrl()}/v1/me`, {
      method: "GET",
      headers,
      cache: "no-store",
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function GET() {
  const ok = await hasAuthenticatedSession();
  if (!ok) {
    return NextResponse.json(
      { detail: "Authentication required to inspect AI artifacts" },
      { status: 401 },
    );
  }
  const artifacts = await loadAiArtifacts();
  return NextResponse.json(artifacts);
}
