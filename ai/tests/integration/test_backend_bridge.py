"""Integration tests verifying portable artifact loading and Part 1 <-> Part 2 runtime bridges."""

from __future__ import annotations

import json
from pathlib import Path

from ai.inference.loader import load_mule_artifact, load_payer_artifact
from ai.reproducibility import AI_ROOT
from prahari.adapters.models.ai_bridge import AiPayerModelBridge
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import SessionSignals


def test_portable_artifact_loader_remaps_moved_container_paths(tmp_path: Path) -> None:
    src_payer = AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
    payer_data = json.loads(src_payer.read_text(encoding="utf-8"))
    payer_data["artifact_path"] = "/app/old_build/models/payer-lgbm-v1.lgbm.json"
    payer_data["onnx_artifact_path"] = "/app/old_build/models/payer-lgbm-v1.onnx"
    if payer_data.get("calibration"):
        payer_data["calibration"]["calibrator_artifact_path"] = (
            "/app/old_build/calibrators/payer-lgbm-v1_calibrator.json"
        )
    moved_payer = tmp_path / "moved-payer.manifest.json"
    moved_payer.write_text(json.dumps(payer_data), encoding="utf-8")

    loaded_payer = load_payer_artifact(moved_payer, prefer_onnx=True)
    assert loaded_payer.onnx_session is not None
    assert loaded_payer.calibrator is not None

    src_mule = AI_ROOT / "artifacts" / "manifests" / "mule-hybrid-v1.manifest.json"
    mule_data = json.loads(src_mule.read_text(encoding="utf-8"))
    mule_data["artifact_path"] = "/app/old_build/models/mule-hybrid-v1.xgb.json"
    if mule_data.get("calibration"):
        # Remap whichever calibrator the selected hybrid variant uses (selection is data-driven).
        cal_name = Path(mule_data["calibration"]["calibrator_artifact_path"]).name
        mule_data["calibration"]["calibrator_artifact_path"] = f"/app/old_build/calibrators/{cal_name}"
    moved_mule = tmp_path / "moved-mule.manifest.json"
    moved_mule.write_text(json.dumps(mule_data), encoding="utf-8")

    loaded_mule = load_mule_artifact(moved_mule)
    assert loaded_mule.model is not None


def test_part1_ai_payer_bridge_executes_real_onnx_and_shap() -> None:
    bridge = AiPayerModelBridge()
    assert bridge.is_onnx_active is True
    assert "payer-lgbm-v1" in bridge.model_label

    res = bridge.score(
        features=FeatureSchemaFs1(
            out_count_1h=4,
            out_count_24h=7,
            out_sum_24h_paise=2_000_000,
            new_payees_7d=3,
            payer_amount_stats_n=12,
            payer_amount_mean_log=6.6,
            payer_amount_m2_log=1.3,
            first_time_payee=True,
            payee_account_age_days=5,
            payee_local_mule_score=0.80,
        ),
        amount_paise=1_500_000,
        customer_age_years=64,
        hour_ist=21,
        session=SessionSignals(on_active_call=True, call_duration_seconds=360, screen_share_active=True),
    )
    assert 0.0 <= res.score <= 1.0
    assert res.band in ("LOW", "MEDIUM", "HIGH")
    assert len(res.top_reasons) >= 1
