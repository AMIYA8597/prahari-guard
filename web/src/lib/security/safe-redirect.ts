const FALLBACK_PATH = "/dashboard";
const SENTINEL_ORIGIN = "https://prahari.invalid";

function hasUnsafeChar(value: string): boolean {
  for (const ch of value) {
    const code = ch.charCodeAt(0);
    if (ch === "\\" || code < 0x20 || code === 0x7f) return true;
  }
  return false;
}

/**
 * Return a same-origin path for a post-sign-in redirect, or the dashboard.
 *
 * A prefix check alone is not enough: browsers treat `\` like `/`, so `/\evil.example`
 * becomes `//evil.example`, and control characters can be stripped by the URL parser.
 * The value is parsed against a fixed origin and accepted only if it stays there.
 */
export function sanitizeNextPath(nextParam: string | null | undefined): string {
  if (!nextParam || nextParam.length > 2048) return FALLBACK_PATH;
  if (!nextParam.startsWith("/") || nextParam.startsWith("//")) return FALLBACK_PATH;
  // Reject backslashes and ASCII control characters before the URL parser can normalise them.
  if (hasUnsafeChar(nextParam)) return FALLBACK_PATH;
  let parsed: URL;
  try {
    parsed = new URL(nextParam, SENTINEL_ORIGIN);
  } catch {
    return FALLBACK_PATH;
  }
  if (parsed.origin !== SENTINEL_ORIGIN) return FALLBACK_PATH;
  return `${parsed.pathname}${parsed.search}${parsed.hash}`;
}
