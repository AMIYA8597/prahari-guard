import { createServerClient, type CookieOptions } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { buildCsp, cspOptionsFromEnv, newNonce } from "@/lib/security/csp";
import { hardenSupabaseCookie } from "@/lib/supabase/cookies";

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  // Nonce-based CSP for every response. Next.js reads the nonce from the request's
  // Content-Security-Policy header and stamps it on its own inline/bootstrap scripts.
  const nonce = newNonce();
  const csp = buildCsp(cspOptionsFromEnv(nonce));
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);

  if (!pathname.startsWith("/dashboard")) {
    return response;
  }

  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const supabaseConfigured = Boolean(url && key && !key.includes("replace_with_supabase"));

  let hasSupabaseUser = false;
  if (supabaseConfigured && url && key) {
    const supabase = createServerClient(url, key, {
      cookieOptions: hardenSupabaseCookie(undefined),
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(cookiesToSet: Array<{ name: string; value: string; options?: CookieOptions }>) {
          for (const { name, value, options } of cookiesToSet) {
            request.cookies.set(name, value);
            // Refreshed session cookies stay HttpOnly (never readable by page scripts).
            response.cookies.set(name, value, hardenSupabaseCookie(options));
          }
        },
      },
    });
    const { data } = await supabase.auth.getUser();
    hasSupabaseUser = Boolean(data.user);
  }

  const hasHttpOnlyToken = Boolean(request.cookies.get("prahari_access_token")?.value);

  if (!hasSupabaseUser && !hasHttpOnlyToken) {
    const signInUrl = new URL("/signin", request.url);
    const nextPath = `${pathname}${search}`;
    if (nextPath.startsWith("/") && !nextPath.startsWith("//")) {
      signInUrl.searchParams.set("next", nextPath);
    }
    const redirect = NextResponse.redirect(signInUrl);
    redirect.headers.set("Content-Security-Policy", csp);
    return redirect;
  }

  return response;
}

export const config = {
  // Everything except static build assets, so every HTML page carries the nonce CSP.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
