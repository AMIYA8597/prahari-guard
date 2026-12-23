/**
 * Per-request Content-Security-Policy.
 *
 * Scripts are allowed only with the per-request nonce (plus `'strict-dynamic'` so the
 * Next.js runtime can load its own chunks). There is no `'unsafe-inline'` for scripts:
 * an injected `<script>` or inline event handler cannot run, so an XSS cannot read a
 * session. Styles keep `'unsafe-inline'` because next/font and Radix inject inline
 * styles; style injection cannot execute code.
 */

export interface CspOptions {
  nonce: string;
  isDev: boolean;
  apiOrigin: string;
}

function originOf(raw: string | undefined, fallback: string): string {
  if (!raw) return fallback;
  try {
    return new URL(raw).origin;
  } catch {
    return fallback;
  }
}

export function cspOptionsFromEnv(nonce: string): CspOptions {
  return {
    nonce,
    isDev: process.env.NODE_ENV !== "production",
    apiOrigin: originOf(process.env.NEXT_PUBLIC_API_BASE_URL, "http://127.0.0.1:8000"),
  };
}

export function buildCsp({ nonce, isDev, apiOrigin }: CspOptions): string {
  // React dev tooling needs eval; production never gets it.
  const scriptSrc = `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDev ? " 'unsafe-eval'" : ""}`;
  return [
    "default-src 'self'",
    scriptSrc,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    // No Supabase origin: Supabase Auth runs server-side (/api/auth/supabase), never in the page.
    `connect-src 'self' ${apiOrigin}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function newNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}
