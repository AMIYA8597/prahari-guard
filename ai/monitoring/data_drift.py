"""Data drift detection: PSI, Kolmogorov-Smirnov tests, missingness shifts, and Evidently export."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from scipy import stats

from ai.config_loader import load_ai_config

DriftSeverity = Literal["NORMAL", "WATCH", "DEGRADED", "CRITICAL"]

_SEVERITY_ORDER: dict[DriftSeverity, int] = {
    "NORMAL": 0,
    "WATCH": 1,
    "DEGRADED": 2,
    "CRITICAL": 3,
}


def max_severity(*severities: DriftSeverity) -> DriftSeverity:
    best: DriftSeverity = "NORMAL"
    for sev in severities:
        if _SEVERITY_ORDER[sev] > _SEVERITY_ORDER[best]:
            best = sev
    return best


class FeatureDriftMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str
    psi: float = Field(ge=0.0)
    ks_stat: float = Field(ge=0.0, le=1.0)
    ks_pvalue: float = Field(ge=0.0, le=1.0)
    ref_mean: float
    cur_mean: float
    ref_missing_rate: float = Field(ge=0.0, le=1.0)
    cur_missing_rate: float = Field(ge=0.0, le=1.0)
    missingness_delta: float
    severity: DriftSeverity


class DataDriftReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drift_version: str = "drift-v1"
    model_kind: str
    evaluated_at: datetime
    reference_rows: int = Field(ge=0)
    current_rows: int = Field(ge=0)
    features: list[FeatureDriftMetric] = Field(default_factory=list)
    overall_severity: DriftSeverity
    max_psi: float = Field(ge=0.0)
    drifted_features: list[str] = Field(default_factory=list)


def compute_psi(reference: np.ndarray, current: np.ndarray, *, bins: int = 10) -> float:
    """Compute Population Stability Index using reference quantiles and Laplace smoothing."""
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    ref = ref[np.isfinite(ref)]
    cur = cur[np.isfinite(cur)]
    if len(ref) == 0 or len(cur) == 0:
        return 0.0

    categories = np.union1d(ref, cur)
    if len(categories) <= bins:
        # Discrete / low-cardinality feature (flags, counts, step-shaped calibrated scores): bin by
        # value. Quantile edges collapse a rare 0/1 flag into one bin and report PSI = 0 no matter
        # how much its prevalence moves.
        ref_counts = np.array([np.sum(ref == c) for c in categories], dtype=float)
        cur_counts = np.array([np.sum(cur == c) for c in categories], dtype=float)
    else:
        quantiles = np.linspace(0.0, 1.0, bins + 1)
        edges = np.unique(np.quantile(ref, quantiles))
        if len(edges) < 2:
            # Degenerate constant feature in reference: check if current differs
            ref_val = float(ref[0])
            frac_diff = float(np.mean(np.abs(cur - ref_val) > 1e-9))
            return 0.0 if frac_diff == 0.0 else float(min(1.0, frac_diff * 2.0))
        edges[0] = -np.inf
        edges[-1] = np.inf
        ref_counts, _ = np.histogram(ref, bins=edges)
        cur_counts, _ = np.histogram(cur, bins=edges)

    eps = 1e-6
    ref_pct = np.clip(ref_counts / max(len(ref), 1), eps, None)
    cur_pct = np.clip(cur_counts / max(len(cur), 1), eps, None)
    ref_pct = ref_pct / ref_pct.sum()
    cur_pct = cur_pct / cur_pct.sum()

    psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))
    return max(0.0, psi)


def _classify_feature_severity(
    psi: float,
    ks_pvalue: float,
    missing_delta: float,
    *,
    watch: float,
    degraded: float,
    critical: float,
    ks_alpha: float,
) -> DriftSeverity:
    if psi >= critical or abs(missing_delta) >= 0.15:
        return "CRITICAL"
    if psi >= degraded or abs(missing_delta) >= 0.08:
        return "DEGRADED"
    if psi >= watch or ks_pvalue < ks_alpha:
        return "WATCH"
    return "NORMAL"


def evaluate_feature_drift(
    reference_df: pd.DataFrame,
    current_df: pd.DataFrame,
    features: list[str] | None = None,
    *,
    config: dict[str, Any] | None = None,
    model_kind: str = "PAYER_APP",
    evaluated_at: datetime | None = None,
) -> DataDriftReport:
    """Compute per-feature PSI, two-sample KS statistics, and missingness drift."""
    cfg = config if config is not None else load_ai_config("drift.yaml")
    psi_thr = cfg.get("psi_thresholds", {"watch": 0.10, "degraded": 0.20, "critical": 0.30})
    ks_alpha = float(cfg.get("ks_alpha", 0.01))
    if features is None:
        key = "monitored_payer_features" if model_kind == "PAYER_APP" else "monitored_mule_features"
        features = [str(f) for f in cfg.get(key, [])]

    metrics: list[FeatureDriftMetric] = []
    drifted: list[str] = []
    overall: DriftSeverity = "NORMAL"

    for col in features:
        if col not in reference_df.columns or col not in current_df.columns:
            continue
        ref_raw = pd.to_numeric(reference_df[col], errors="coerce").to_numpy(dtype=float)
        cur_raw = pd.to_numeric(current_df[col], errors="coerce").to_numpy(dtype=float)

        ref_missing = float(np.mean(~np.isfinite(ref_raw))) if len(ref_raw) else 0.0
        cur_missing = float(np.mean(~np.isfinite(cur_raw))) if len(cur_raw) else 0.0
        missing_delta = cur_missing - ref_missing

        ref_clean = ref_raw[np.isfinite(ref_raw)]
        cur_clean = cur_raw[np.isfinite(cur_raw)]

        psi = compute_psi(ref_clean, cur_clean)
        if len(ref_clean) > 1 and len(cur_clean) > 1:
            ks_res = stats.ks_2samp(ref_clean, cur_clean)
            ks_stat = float(ks_res.statistic)
            ks_p = float(ks_res.pvalue)
        else:
            ks_stat = 0.0
            ks_p = 1.0

        sev = _classify_feature_severity(
            psi,
            ks_p,
            missing_delta,
            watch=float(psi_thr.get("watch", 0.10)),
            degraded=float(psi_thr.get("degraded", 0.20)),
            critical=float(psi_thr.get("critical", 0.30)),
            ks_alpha=ks_alpha,
        )
        overall = max_severity(overall, sev)
        if sev != "NORMAL":
            drifted.append(col)

        metrics.append(
            FeatureDriftMetric(
                feature=col,
                psi=round(psi, 6),
                ks_stat=round(ks_stat, 6),
                ks_pvalue=round(ks_p, 6),
                ref_mean=round(float(np.mean(ref_clean)) if len(ref_clean) else 0.0, 6),
                cur_mean=round(float(np.mean(cur_clean)) if len(cur_clean) else 0.0, 6),
                ref_missing_rate=round(ref_missing, 6),
                cur_missing_rate=round(cur_missing, 6),
                missingness_delta=round(missing_delta, 6),
                severity=sev,
            )
        )

    max_psi = max((m.psi for m in metrics), default=0.0)
    return DataDriftReport(
        drift_version=str(cfg.get("drift_version", "drift-v1")),
        model_kind=model_kind,
        evaluated_at=evaluated_at or datetime.now(UTC),
        reference_rows=len(reference_df),
        current_rows=len(current_df),
        features=metrics,
        overall_severity=overall,
        max_psi=round(max_psi, 6),
        drifted_features=drifted,
    )


def export_evidently_drift_report(
    reference_df: pd.DataFrame,
    current_df: pd.DataFrame,
    features: list[str],
    output_html: str | Path,
    *,
    output_json: str | Path | None = None,
) -> dict[str, Any]:
    """Generate an HTML (and optional JSON) Evidently DataDriftPreset report."""
    from evidently import Report
    from evidently.presets import DataDriftPreset

    cols = [c for c in features if c in reference_df.columns and c in current_df.columns]
    ref_sub = reference_df[cols].copy()
    cur_sub = current_df[cols].copy()

    report = Report([DataDriftPreset()])
    snapshot = report.run(cur_sub, ref_sub)

    html_path = Path(output_html)
    html_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot.save_html(str(html_path))

    if output_json is not None:
        json_path = Path(output_json)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot.save_json(str(json_path))

    return dict(snapshot.dict())
