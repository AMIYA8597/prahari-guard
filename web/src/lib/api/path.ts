/**
 * Build an API path with every interpolated value URI-encoded as a single path segment.
 *
 * Route params come from the URL bar, so a value like `../admin/users` or `x?y` must never
 * change which backend endpoint is called. Literal template parts (including `:action`
 * suffixes) are kept verbatim.
 */
export function apiPath(
  strings: TemplateStringsArray,
  ...values: Array<string | number | null | undefined>
): string {
  let out = strings[0] ?? "";
  values.forEach((value, i) => {
    if (value === null || value === undefined || value === "") {
      // Fail closed: never call `/v1/payments/null` or collapse a segment into its parent.
      throw new Error("apiPath: a path parameter is missing");
    }
    out += encodeURIComponent(String(value)) + (strings[i + 1] ?? "");
  });
  return out;
}
