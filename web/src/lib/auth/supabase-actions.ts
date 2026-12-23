/**
 * Browser-side calls to the server-side Supabase Auth route. The browser never holds a Supabase
 * token: the session lives in HttpOnly cookies and API calls go through `/api/proxy`.
 */
export type SupabaseAuthAction =
  | { action: "password"; email: string; password: string }
  | { action: "mfa_verify"; code: string }
  | { action: "mfa_enroll" }
  | { action: "mfa_enroll_verify"; factor_id: string; code: string }
  | { action: "invite_verify"; token_hash: string }
  | { action: "signup"; email: string; password: string; display_name?: string }
  | { action: "signout" };

export async function supabaseAuth<T = { ok: true }>(body: SupabaseAuthAction): Promise<T> {
  const res = await fetch("/api/auth/supabase", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const json = (await res.json().catch(() => ({}))) as { detail?: string } & T;
  if (!res.ok) {
    throw new Error(json.detail || "Authentication request failed");
  }
  return json;
}
