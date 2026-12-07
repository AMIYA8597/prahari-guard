import type { NextRequest } from "next/server";

/**
 * Verify same-origin CSRF protection for state-changing BFF routes.
 * Checks Origin (preferred) or Referer against the request Host header.
 */
export function verifySameOriginCsrf(request: NextRequest): boolean {
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (!host) {
    return false;
  }

  const origin = request.headers.get("origin");
  if (origin) {
    try {
      const parsed = new URL(origin);
      return parsed.host.toLowerCase() === host.toLowerCase();
    } catch {
      return false;
    }
  }

  const referer = request.headers.get("referer");
  if (referer) {
    try {
      const parsed = new URL(referer);
      return parsed.host.toLowerCase() === host.toLowerCase();
    } catch {
      return false;
    }
  }

  // Non-browser / direct curl callers without Origin/Referer must supply a custom header
  return request.headers.get("x-prahari-csrf") === "1";
}
