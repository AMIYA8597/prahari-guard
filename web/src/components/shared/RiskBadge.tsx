import { AlertTriangle, CheckCircle2, HelpCircle, Info, ShieldAlert } from "lucide-react";
import {
  resolveRiskBand,
  RISK_VISUALS,
  type AssessmentStatus,
  type RiskBand,
} from "@/lib/constants/risk";
import { cn } from "@/lib/utils/cn";

export interface RiskBadgeProps {
  score?: number | null;
  band?: string | null;
  status?: AssessmentStatus;
  showScore?: boolean;
  className?: string;
}

export function RiskBadge({
  score,
  band,
  status = "AVAILABLE",
  showScore = false,
  className,
}: RiskBadgeProps) {
  const resolved: RiskBand = resolveRiskBand(score, band, status);
  const meta = RISK_VISUALS[resolved];

  const Icon =
    resolved === "CRITICAL" || resolved === "HIGH"
      ? ShieldAlert
      : resolved === "MEDIUM"
        ? AlertTriangle
        : resolved === "GUARDED"
          ? Info
          : resolved === "LOW"
            ? CheckCircle2
            : HelpCircle;

  const displayLabel =
    status === "STALE"
      ? `${meta.label} (Stale)`
      : status === "FALLBACK_USED"
        ? `${meta.label} (Fallback)`
        : status === "UNAVAILABLE" || status === "INVALID"
          ? "Unavailable"
          : meta.label;

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap",
        meta.badgeClass,
        className,
      )}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{displayLabel}</span>
      {showScore && score !== null && score !== undefined && status !== "UNAVAILABLE" && status !== "INVALID" ? (
        <span className="tabular-nums opacity-85">({(score * 100).toFixed(1)}%)</span>
      ) : null}
    </span>
  );
}
