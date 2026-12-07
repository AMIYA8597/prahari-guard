const INR_FORMATTER = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const INR_COMPACT_FORMATTER = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

/**
 * Format integer paise as INR using Indian digit grouping (e.g. ₹4,80,000.00).
 * Never stores or computes financial amounts as floats.
 */
export function formatPaiseToInr(paise: number | null | undefined, compact = false): string {
  if (paise === null || paise === undefined || Number.isNaN(paise)) {
    return "—";
  }
  const rupees = paise / 100;
  return compact && paise % 100 === 0
    ? INR_COMPACT_FORMATTER.format(rupees)
    : INR_FORMATTER.format(rupees);
}
