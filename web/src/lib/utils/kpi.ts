/**
 * Format a dashboard KPI count.
 *
 * Prefers the exact server-side count from `GET /v1/dashboard/summary`. When that is not
 * available (still loading, failed, or the section was not returned), falls back to the count
 * observed in a bounded list page and appends "+" if the page was truncated, so a partial
 * count is never shown as an exact total.
 */
export function formatKpiCount(
  exact: number | null | undefined,
  pageCount: number,
  pageHasMore: boolean | undefined,
): string {
  if (typeof exact === "number" && Number.isInteger(exact) && exact >= 0) {
    return String(exact);
  }
  return `${pageCount}${pageHasMore ? "+" : ""}`;
}
