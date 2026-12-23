import type { CookieOptions } from "@supabase/ssr";

/**
 * Supabase session cookies are always HttpOnly: the browser never runs supabase-js against
 * them, so client JavaScript (and any XSS) cannot read the access or refresh token. Every
 * Supabase Auth call goes through `/api/auth/supabase` on the server.
 */
export function hardenSupabaseCookie(options: CookieOptions | undefined): CookieOptions {
  return {
    ...options,
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production" || options?.secure === true,
    path: options?.path ?? "/",
  };
}
