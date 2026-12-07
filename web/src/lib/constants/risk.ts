export type RiskBand = "LOW" | "GUARDED" | "MEDIUM" | "HIGH" | "CRITICAL" | "UNKNOWN";

export type AssessmentStatus =
  | "AVAILABLE"
  | "STALE"
  | "UNAVAILABLE"
  | "INVALID"
  | "FALLBACK_USED";

export interface RiskVisualMeta {
  band: RiskBand;
  label: string;
  badgeClass: string;
  dotClass: string;
  barClass: string;
  textClass: string;
}

export const RISK_VISUALS: Record<RiskBand, RiskVisualMeta> = {
  LOW: {
    band: "LOW",
    label: "Low Risk",
    badgeClass: "bg-emerald-50 text-emerald-800 border-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-200 dark:border-emerald-700",
    dotClass: "bg-emerald-600",
    barClass: "bg-emerald-600",
    textClass: "text-emerald-700 dark:text-emerald-300",
  },
  GUARDED: {
    band: "GUARDED",
    label: "Guarded",
    badgeClass: "bg-teal-50 text-teal-800 border-teal-300 dark:bg-teal-950/60 dark:text-teal-200 dark:border-teal-700",
    dotClass: "bg-teal-600",
    barClass: "bg-teal-600",
    textClass: "text-teal-700 dark:text-teal-300",
  },
  MEDIUM: {
    band: "MEDIUM",
    label: "Medium Risk",
    badgeClass: "bg-amber-50 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-700",
    dotClass: "bg-amber-600",
    barClass: "bg-amber-500",
    textClass: "text-amber-800 dark:text-amber-300",
  },
  HIGH: {
    band: "HIGH",
    label: "High Risk",
    badgeClass: "bg-orange-50 text-orange-900 border-orange-300 dark:bg-orange-950/60 dark:text-orange-200 dark:border-orange-700",
    dotClass: "bg-orange-600",
    barClass: "bg-orange-500",
    textClass: "text-orange-800 dark:text-orange-300",
  },
  CRITICAL: {
    band: "CRITICAL",
    label: "Critical Risk",
    badgeClass: "bg-red-50 text-red-900 border-red-300 dark:bg-red-950/60 dark:text-red-200 dark:border-red-700",
    dotClass: "bg-red-600",
    barClass: "bg-red-600",
    textClass: "text-red-800 dark:text-red-300",
  },
  UNKNOWN: {
    band: "UNKNOWN",
    label: "Unavailable",
    badgeClass: "bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-600",
    dotClass: "bg-slate-500",
    barClass: "bg-slate-400",
    textClass: "text-slate-600 dark:text-slate-400",
  },
};

/**
 * Derive a display RiskBand only when an assessment is available.
 * Never maps missing/unavailable scores to LOW risk.
 */
export function resolveRiskBand(
  score: number | null | undefined,
  explicitBand?: string | null,
  status: AssessmentStatus = "AVAILABLE",
): RiskBand {
  if (status === "UNAVAILABLE" || status === "INVALID") {
    return "UNKNOWN";
  }
  if (explicitBand) {
    const upper = explicitBand.toUpperCase();
    if (upper === "LOW" || upper === "GUARDED" || upper === "MEDIUM" || upper === "HIGH" || upper === "CRITICAL") {
      return upper;
    }
  }
  if (score === null || score === undefined || Number.isNaN(score)) {
    return "UNKNOWN";
  }
  if (score >= 0.85) return "CRITICAL";
  if (score >= 0.65) return "HIGH";
  if (score >= 0.4) return "MEDIUM";
  if (score >= 0.2) return "GUARDED";
  return "LOW";
}
