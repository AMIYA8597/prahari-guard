"""Tests for explainability validation, drift monitoring, concept drift, and Evidently reports."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from ai.config_loader import load_ai_config
from ai.explainability.explanation_validator import validate_graph_evidence, validate_payer_reasons
from ai.features.payer.builder import build_offline_payer_feature_dataset
from ai.monitoring import (
    build_monitoring_report,
    compute_psi,
    evaluate_calibration_health,
    evaluate_concept_drift,
    evaluate_feature_drift,
    evaluate_latency_health,
    evaluate_prediction_drift,
    export_evidently_drift_report,
    save_monitoring_report,
)
from ai.schemas.explanation_schema import GraphEvidenceItem, ReasonContributionItem
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset


def test_explanation_validator_catches_causal_overclaims_and_unknown_entities() -> None:
    reasons = [
        ReasonContributionItem(
            code="SESSION_ACTIVE_CALL_HIGH",
            direction="INCREASED_RISK",
            feature_name="is_on_call_during_payment",
            attribution_value=0.42,
            analyst_text="Customer was on an active call during transfer.",
        ),
        ReasonContributionItem(
            code="BAD",
            direction="INCREASED_RISK",
            feature_name="amount_z_score",
            attribution_value=0.20,
            analyst_text="This feature proves fraud and caused a scam.",
        ),
    ]
    errs = validate_payer_reasons(reasons, max_reasons=3)
    assert any("caused a scam" in e for e in errs)

    graph_ev = [
        GraphEvidenceItem(
            explanation_code="FAN_IN",
            summary="Multiple payers sent funds within 1h.",
            supporting_account_refs=["acct-real", "acct-ghost"],
            supporting_txn_refs=["txn-real"],
            relationship_type="TXN_FLOW",
            time_window="24h",
            model_version="graphsage-v1",
            graph_snapshot_version="snap-001",
            confidence_limitation="Graph metrics reflect structural association, not proof of intent.",
        )
    ]
    g_errs = validate_graph_evidence(
        graph_ev,
        known_accounts={"acct-real"},
        known_txns={"txn-real"},
    )
    assert len(g_errs) == 1
    assert "acct-ghost" in g_errs[0]


def test_monitoring_detects_scamworld_shift_and_handles_missing_labels(tmp_path: Path) -> None:
    cfg = load_ai_config("drift.yaml")
    ref_ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, drift_preset="baseline", num_days=14))
    drifted_ds = generate_scamworld_dataset(
        ScamWorldConfig(
            seed=77,
            drift_preset="amount_smurfing",
            num_days=14,
            start_ts=datetime(2026, 11, 20, 0, 0, tzinfo=UTC),
        )
    )
    ref_df = build_offline_payer_feature_dataset(ref_ds.transactions_df, ref_ds.accounts_df)
    cur_df = build_offline_payer_feature_dataset(drifted_ds.transactions_df, drifted_ds.accounts_df)

    cutoff_ref = ref_ds.config.start_ts + timedelta(days=4)
    cutoff_cur = drifted_ds.config.start_ts + timedelta(days=4)
    ref_post = ref_df[ref_df["event_ts"] >= cutoff_ref].reset_index(drop=True)
    cur_post = cur_df[cur_df["event_ts"] >= cutoff_cur].reset_index(drop=True)

    # Identical distributions should have ~0 PSI
    assert compute_psi(ref_post["amount_paise"].to_numpy(), ref_post["amount_paise"].to_numpy()) < 1e-6

    monitored = ["amount_paise", "amount_z_score", "out_count_24h"]
    data_drift = evaluate_feature_drift(ref_post, cur_post, monitored, config=cfg, model_kind="PAYER_APP")
    assert data_drift.overall_severity in ("WATCH", "DEGRADED", "CRITICAL")
    assert data_drift.max_psi > 0.0
    assert compute_psi(np.linspace(0, 1, 200), np.linspace(0.5, 1.5, 200)) > 0.25

    pred_drift = evaluate_prediction_drift(
        np.linspace(0.05, 0.25, 200),
        np.linspace(0.45, 0.85, 200),
        model_kind="PAYER_APP",
    )
    assert pred_drift.severity == "CRITICAL"

    # Delayed labels unavailable must not crash or fabricate metrics
    cal_missing = evaluate_calibration_health(None, None)
    assert cal_missing.status == "LABELS_UNAVAILABLE"
    concept_missing = evaluate_concept_drift(None, None, reference_pr_auc=0.98)
    assert concept_missing.status == "LABELS_UNAVAILABLE"

    # Concept drift with degraded labels
    y_true = np.array([0] * 90 + [1] * 10)
    y_bad_prob = np.full(100, 0.15)
    concept_bad = evaluate_concept_drift(y_true, y_bad_prob, reference_pr_auc=0.98)
    assert concept_bad.status == "CRITICAL"

    lat = evaluate_latency_health([1.0, 2.0, 3.0, 4.0], fallback_rate=0.0, budget_p95_ms=100.0)
    assert lat.severity == "NORMAL"

    combined = build_monitoring_report(
        model_name="payer_app_risk",
        model_version="payer-lgbm-v1",
        data_drift=data_drift,
        prediction_drift=pred_drift,
        calibration_health=cal_missing,
        concept_drift=concept_bad,
        latency_health=lat,
    )
    assert combined.retraining_recommendation.recommended is True
    assert combined.retraining_recommendation.auto_retrain_triggered is False
    assert combined.retraining_recommendation.requires_human_approval is True

    jp, mp = save_monitoring_report(combined, tmp_path / "reports")
    assert jp.exists()
    assert mp.exists()

    ev_dict = export_evidently_drift_report(
        ref_post,
        cur_post,
        monitored,
        output_html=tmp_path / "reports" / "ev.html",
        output_json=tmp_path / "reports" / "ev.json",
    )
    assert (tmp_path / "reports" / "ev.html").exists()
    assert isinstance(ev_dict, dict)
