import { createServerClient, type CookieOptions } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const response = NextResponse.next({ request });

  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const supabaseConfigured = Boolean(url && key && !key.includes("replace_with_supabase"));

  let hasSupabaseUser = false;
  if (supabaseConfigured && url && key) {
    const supabase = createServerClient(url, key, {
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(cookiesToSet: Array<{ name: string; value: string; options?: CookieOptions }>) {
          for (const { name, value, options } of cookiesToSet) {
            request.cookies.set(name, value);
            response.cookies.set(name, value, options);
          }
        },
      },
    });
    const { data } = await supabase.auth.getUser();
    hasSupabaseUser = Boolean(data.user);
  }

  const hasHttpOnlyToken = Boolean(request.cookies.get("prahari_access_token")?.value);

  if (pathname.startsWith("/dashboard") && !hasSupabaseUser && !hasHttpOnlyToken) {
    const signInUrl = new URL("/signin", request.url);
    const nextPath = `${pathname}${search}`;
    if (nextPath.startsWith("/") && !nextPath.startsWith("//")) {
      signInUrl.searchParams.set("next", nextPath);
    }
    return NextResponse.redirect(signInUrl);
  }

  return response;
}

export const config = {
  matcher: ["/dashboard/:path*"],
};
