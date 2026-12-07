import { resolveRiskBand, RISK_VISUALS, type AssessmentStatus } from "@/lib/constants/risk";
import { cn } from "@/lib/utils/cn";
import { RiskBadge } from "./RiskBadge";

export interface ScoreIndicatorProps {
  label: string;
  score: number | null | undefined;
  band?: string | null;
  status?: AssessmentStatus;
  modelVersion?: string | null;
  timestampLabel?: string | null;
  className?: string;
}

export function ScoreIndicator({
  label,
  score,
  band,
  status = "AVAILABLE",
  modelVersion,
  timestampLabel,
  className,
}: ScoreIndicatorProps) {
  const resolved = resolveRiskBand(score, band, status);
  const meta = RISK_VISUALS[resolved];
  const pct =
    score !== null && score !== undefined && status !== "UNAVAILABLE" && status !== "INVALID"
      ? Math.max(0, Math.min(100, Math.round(score * 100)))
      : 0;

  return (
    <div className={cn("rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 p-3.5", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">{label}</span>
        <RiskBadge score={score} band={band} status={status} />
      </div>

      <div className="mt-2.5 flex items-baseline justify-between gap-3">
        <span className="tabular-nums text-2xl font-semibold text-[var(--ink-primary)]">
          {score !== null && score !== undefined && status !== "UNAVAILABLE" && status !== "INVALID"
            ? score.toFixed(4)
            : "—"}
        </span>
        <span className="text-xs text-[var(--ink-muted)]">
          {status === "STALE"
            ? "Assessment stale — refresh advised"
            : status === "FALLBACK_USED"
              ? "Baseline heuristic fallback active"
              : status === "UNAVAILABLE"
                ? "Model signal unavailable"
                : "Calibrated risk indicator (not proof of fraud)"}
        </span>
      </div>

      <div
        className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
        role="progressbar"
        aria-label={`${label} risk score`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <div className={cn("h-full transition-all", meta.barClass)} style={{ width: `${pct}%` }} />
      </div>

      {(modelVersion || timestampLabel) && (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--ink-muted)]">
          {modelVersion ? <span className="font-mono">Model: {modelVersion}</span> : <span />}
          {timestampLabel ? <span className="tabular-nums">{timestampLabel}</span> : null}
        </div>
      )}
    </div>
  );
}
