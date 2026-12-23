"""Generate baseline vs drifted ScamWorld monitoring reports (JSON + Markdown + Evidently HTML)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from time import perf_counter

import numpy as np

from ai.config_loader import load_ai_config
from ai.features.payer.builder import build_offline_payer_feature_dataset
from ai.features.versioning import PAYER_MODEL_NUMERIC_FEATURES
from ai.inference.loader import LoadedPayerArtifact, load_payer_artifact
from ai.monitoring import (
    build_monitoring_report,
    evaluate_calibration_health,
    evaluate_concept_drift,
    evaluate_feature_drift,
    evaluate_latency_health,
    evaluate_prediction_drift,
    export_evidently_drift_report,
    save_monitoring_report,
)
from ai.reproducibility import AI_ROOT
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


def _measure_row_latencies_ms(
    loaded: LoadedPayerArtifact, x_rows: np.ndarray, *, limit: int = 200
) -> list[float]:
    """Time real single-row scoring (model + calibrator) on current-window rows."""
    samples: list[float] = []
    for row in x_rows[:limit]:
        t0 = perf_counter()
        raw = loaded.predict_raw(row.reshape(1, -1))
        if loaded.calibrator is not None:
            loaded.calibrator.predict_proba(np.asarray([raw]))
        samples.append((perf_counter() - t0) * 1000.0)
    if not samples:
        msg = "No current-window rows to measure latency on"
        raise ValueError(msg)
    return samples


def run_drift_monitoring_demo(
    *,
    preset: str = "amount_smurfing",
    export_html: bool = True,
) -> tuple[str, str]:
    drift_cfg = load_ai_config("drift.yaml")
    ref_ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, drift_preset="baseline", num_days=18))
    cur_ds = generate_scamworld_dataset(
        ScamWorldConfig(
            seed=108,
            drift_preset=preset,
            num_days=18,
            start_ts=datetime(2026, 11, 20, 0, 0, tzinfo=UTC),
        )
    )

    # Same feature flags as training (models/payer/train.py), so drift is measured on the inputs
    # the model actually sees in production.
    ref_feat = build_offline_payer_feature_dataset(
        ref_ds.transactions_df, ref_ds.accounts_df, include_payee_risk_snapshot=True, serving_parity=True
    )
    cur_feat = build_offline_payer_feature_dataset(
        cur_ds.transactions_df, cur_ds.accounts_df, include_payee_risk_snapshot=True, serving_parity=True
    )

    # Filter post-warmup rows
    cutoff_ref = ref_ds.config.start_ts + timedelta(days=5)
    cutoff_cur = cur_ds.config.start_ts + timedelta(days=5)
    ref_df = ref_feat[ref_feat["event_ts"] >= cutoff_ref].reset_index(drop=True)
    cur_df = cur_feat[cur_feat["event_ts"] >= cutoff_cur].reset_index(drop=True)

    loaded = load_payer_artifact(
        AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json",
        prefer_onnx=True,
        require_approved=False,
        warmup=True,
    )

    x_ref = ref_df[list(PAYER_MODEL_NUMERIC_FEATURES)].to_numpy(dtype=np.float32)
    x_cur = cur_df[list(PAYER_MODEL_NUMERIC_FEATURES)].to_numpy(dtype=np.float32)
    ref_raw = loaded.native_model.predict_proba(x_ref)
    cur_raw = loaded.native_model.predict_proba(x_cur)
    ref_cal = loaded.calibrator.predict_proba(ref_raw) if loaded.calibrator else ref_raw
    cur_cal = loaded.calibrator.predict_proba(cur_raw) if loaded.calibrator else cur_raw

    y_cur = cur_df["y_app_scam"].to_numpy(dtype=int)

    monitored = [str(f) for f in drift_cfg["monitored_payer_features"]]
    data_drift = evaluate_feature_drift(ref_df, cur_df, monitored, config=drift_cfg, model_kind="PAYER_APP")
    pred_drift = evaluate_prediction_drift(ref_cal, cur_cal, model_kind="PAYER_APP")
    cal_health = evaluate_calibration_health(y_cur, cur_cal)
    if "pr_auc" not in loaded.manifest.metrics:
        msg = "Manifest has no pr_auc metric; refusing to compare drift against an invented baseline"
        raise ValueError(msg)
    ref_pr_auc = float(loaded.manifest.metrics["pr_auc"])
    concept_drift = evaluate_concept_drift(y_cur, cur_cal, reference_pr_auc=ref_pr_auc)
    lat_health = evaluate_latency_health(_measure_row_latencies_ms(loaded, x_cur), fallback_rate=0.0)

    combined = build_monitoring_report(
        model_name=loaded.manifest.model_name,
        model_version=loaded.manifest.model_version,
        data_drift=data_drift,
        prediction_drift=pred_drift,
        calibration_health=cal_health,
        concept_drift=concept_drift,
        latency_health=lat_health,
    )

    report_dir = AI_ROOT / "artifacts" / "reports"
    json_path, md_path = save_monitoring_report(
        combined,
        report_dir,
        stem=f"payer_drift_{preset}",
    )

    if export_html:
        export_evidently_drift_report(
            ref_df,
            cur_df,
            monitored,
            output_html=report_dir / f"evidently_{preset}.html",
            output_json=report_dir / f"evidently_{preset}.json",
        )

    return str(json_path), str(md_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate ScamWorld drift monitoring report.")
    parser.add_argument("--preset", type=str, default="amount_smurfing")
    parser.add_argument("--no-html", action="store_true")
    args = parser.parse_args()
    jp, mp = run_drift_monitoring_demo(preset=args.preset, export_html=not args.no_html)
    print(f"Saved JSON report: {jp}")
    print(f"Saved Markdown report: {mp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
