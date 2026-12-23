/**
 * Whether Supabase Auth is configured. The browser deliberately has no Supabase client: all
 * Supabase Auth calls run server-side in `/api/auth/supabase`, and the session lives only in
 * HttpOnly cookies, so no access or refresh token is ever readable by page scripts.
 */
export function isSupabaseConfigured(): boolean {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  return Boolean(url && key && !key.includes("replace_with_supabase"));
}
