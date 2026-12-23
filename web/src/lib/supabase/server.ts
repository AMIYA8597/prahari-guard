import { createServerClient, type CookieOptions } from "@supabase/ssr";
import { cookies } from "next/headers";
import { hardenSupabaseCookie } from "@/lib/supabase/cookies";

export function supabaseEnv(): { url: string; key: string } | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key || key.includes("replace_with_supabase")) {
    return null;
  }
  return { url, key };
}

export async function createSupabaseServerClient() {
  const env = supabaseEnv();
  if (!env) {
    return null;
  }

  const cookieStore = await cookies();
  return createServerClient(env.url, env.key, {
    cookieOptions: hardenSupabaseCookie(undefined),
    cookies: {
      getAll() {
        return cookieStore.getAll();
      },
      setAll(cookiesToSet: Array<{ name: string; value: string; options?: CookieOptions }>) {
        try {
          for (const { name, value, options } of cookiesToSet) {
            cookieStore.set(name, value, hardenSupabaseCookie(options));
          }
        } catch {
          // Server Components cannot mutate cookies directly; the proxy refreshes them.
        }
      },
    },
  });
}
