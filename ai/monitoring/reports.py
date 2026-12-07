"""Combined drift & health reporting with governed non-automatic retraining recommendations."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ai.monitoring.calibration_monitor import CalibrationMonitorReport
from ai.monitoring.concept_drift import ConceptDriftReport
from ai.monitoring.data_drift import DataDriftReport, DriftSeverity, max_severity
from ai.monitoring.performance_monitor import LatencyHealthReport
from ai.monitoring.prediction_monitor import PredictionDriftReport


class RetrainingRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommended: bool
    requires_human_approval: Literal[True] = True
    auto_retrain_triggered: Literal[False] = False
    reasons: list[str] = Field(default_factory=list)
    suggested_actions: list[str] = Field(default_factory=list)


class CombinedMonitoringReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_version: str = "mon-v1"
    model_name: str
    model_version: str
    generated_at: datetime
    overall_status: DriftSeverity
    data_drift: DataDriftReport
    prediction_drift: PredictionDriftReport
    calibration_health: CalibrationMonitorReport
    concept_drift: ConceptDriftReport
    latency_health: LatencyHealthReport | None = None
    retraining_recommendation: RetrainingRecommendation


def build_monitoring_report(
    *,
    model_name: str,
    model_version: str,
    data_drift: DataDriftReport,
    prediction_drift: PredictionDriftReport,
    calibration_health: CalibrationMonitorReport,
    concept_drift: ConceptDriftReport,
    latency_health: LatencyHealthReport | None = None,
    generated_at: datetime | None = None,
) -> CombinedMonitoringReport:
    """Aggregate all monitoring checks into a single governed monitoring snapshot."""
    statuses: list[DriftSeverity] = [data_drift.overall_severity, prediction_drift.severity]
    if calibration_health.status != "LABELS_UNAVAILABLE":
        statuses.append(calibration_health.status)
    if concept_drift.status != "LABELS_UNAVAILABLE":
        statuses.append(concept_drift.status)
    if latency_health is not None:
        statuses.append(latency_health.severity)

    overall = max_severity(*statuses)

    reasons: list[str] = []
    actions: list[str] = []
    if data_drift.overall_severity in ("DEGRADED", "CRITICAL"):
        reasons.append(
            f"Feature drift {data_drift.overall_severity} (max PSI={data_drift.max_psi:.3f}, "
            f"features={', '.join(data_drift.drifted_features[:5])})"
        )
        actions.append("Inspect drifted input pipeline and ScamWorld/production distribution shift.")
    if prediction_drift.severity in ("DEGRADED", "CRITICAL"):
        reasons.append(
            f"Prediction distribution drift {prediction_drift.severity} "
            f"(score PSI={prediction_drift.score_psi:.3f}, band_shift={prediction_drift.band_shift_max:.3f})"
        )
        actions.append("Review alert-budget thresholds and verify upstream feature freshness.")
    if calibration_health.status in ("DEGRADED", "CRITICAL"):
        reasons.append(f"Calibration drift {calibration_health.status} (ECE={calibration_health.ece:.4f})")
        actions.append("Re-fit calibrator on recent matured outcomes and validate Brier/ECE.")
    if concept_drift.status in ("DEGRADED", "CRITICAL"):
        reasons.append(f"Concept drift {concept_drift.status} (PR-AUC drop={concept_drift.pr_auc_drop:.4f})")
        actions.append(
            "Prepare candidate retrain run for validation, calibration, and Model Governance sign-off."
        )
    if latency_health is not None and latency_health.severity in ("DEGRADED", "CRITICAL"):
        reasons.append(
            f"Latency/fallback degradation {latency_health.severity} "
            f"(p95={latency_health.p95_ms:.2f}ms, fallback_rate={latency_health.fallback_rate:.3f})"
        )
        actions.append("Check ONNX Runtime warm-up and Redis/Postgres feature store latency.")

    if not reasons and overall == "WATCH":
        reasons.append("Minor distribution watch signal detected; continue shadow monitoring.")
        actions.append("Track over next monitoring window before scheduling retraining.")

    return CombinedMonitoringReport(
        model_name=model_name,
        model_version=model_version,
        generated_at=generated_at or datetime.now(UTC),
        overall_status=overall,
        data_drift=data_drift,
        prediction_drift=prediction_drift,
        calibration_health=calibration_health,
        concept_drift=concept_drift,
        latency_health=latency_health,
        retraining_recommendation=RetrainingRecommendation(
            recommended=overall in ("DEGRADED", "CRITICAL"),
            reasons=reasons,
            suggested_actions=actions,
        ),
    )


def save_monitoring_report(
    report: CombinedMonitoringReport,
    output_dir: str | Path,
    *,
    stem: str = "drift_monitoring_report",
) -> tuple[Path, Path]:
    """Persist monitoring report as machine-readable JSON and Markdown summary."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"{stem}.json"
    md_path = out / f"{stem}.md"

    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    lines = [
        f"# Drift & Model Health Report: `{report.model_name}` (`{report.model_version}`)",
        "",
        f"- **Generated at (UTC):** {report.generated_at.isoformat()}",
        f"- **Overall status:** `{report.overall_status}`",
        f"- **Retraining recommended:** `{report.retraining_recommendation.recommended}` "
        f"(auto_retrain_triggered=`{report.retraining_recommendation.auto_retrain_triggered}`, "
        f"requires_human_approval=`{report.retraining_recommendation.requires_human_approval}`)",
        "",
        "## 1. Feature Drift",
        (
            f"- Reference rows: {report.data_drift.reference_rows} "
            f"| Current rows: {report.data_drift.current_rows}"
        ),
        (
            f"- Max PSI: {report.data_drift.max_psi:.4f} "
            f"| Drifted features: {report.data_drift.drifted_features}"
        ),
        "",
        "| Feature | PSI | KS Stat | KS p-value | Missing Delta | Severity |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for f in report.data_drift.features:
        lines.append(
            f"| `{f.feature}` | {f.psi:.4f} | {f.ks_stat:.4f} | {f.ks_pvalue:.4g} | "
            f"{f.missingness_delta:+.4f} | {f.severity} |"
        )
    lines.extend(
        [
            "",
            "## 2. Prediction & Outcome Health",
            (
                f"- Score PSI: {report.prediction_drift.score_psi:.4f} "
                f"(alert rate ref={report.prediction_drift.alert_rate_ref:.4f} "
                f"vs cur={report.prediction_drift.alert_rate_cur:.4f})"
            ),
            (
                f"- Calibration status: `{report.calibration_health.status}` "
                f"— {report.calibration_health.message}"
            ),
            (f"- Concept drift status: `{report.concept_drift.status}` — {report.concept_drift.message}"),
        ]
    )
    if report.latency_health is not None:
        lines.append(
            f"- Latency p50/p95/p99: {report.latency_health.p50_ms:.2f} / "
            f"{report.latency_health.p95_ms:.2f} / {report.latency_health.p99_ms:.2f} ms "
            f"(fallback_rate={report.latency_health.fallback_rate:.4f}, "
            f"status={report.latency_health.severity})"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path
