"""Milestone 4 unit tests for AiPayerModelBridge fallback and scoring contract."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from prahari.adapters.models.ai_bridge import AiPayerModelBridge
from prahari.adapters.models.yaml_loader import load_baseline_payer_model
from prahari.api.v1.deps_b6 import get_payer_model
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import ModelScoreResult, SessionSignals
from prahari.main import create_app
from tests.conftest import make_test_settings


class _BrokenAdapter:
    model_label = "onnx-broken"

    def score(
        self,
        *,
        features: FeatureSchemaFs1,
        amount_paise: int,
        customer_age_years: int | None,
        hour_ist: int,
        session: SessionSignals,
    ) -> ModelScoreResult:
        del features, amount_paise, customer_age_years, hour_ist, session
        msg = "simulated onnx runtime failure"
        raise RuntimeError(msg)


def _sample_features() -> FeatureSchemaFs1:
    return FeatureSchemaFs1(
        out_count_1h=3,
        out_count_24h=6,
        out_sum_24h_paise=1_500_000,
        new_payees_7d=2,
        payer_amount_stats_n=10,
        payer_amount_mean_log=6.5,
        payer_amount_m2_log=1.1,
        first_time_payee=True,
        payee_account_age_days=4,
        payee_local_mule_score=0.82,
    )


def test_ai_payer_bridge_falls_back_cleanly_on_missing_manifest() -> None:
    bridge = AiPayerModelBridge(manifest_path="D:/nonexistent/missing.manifest.json")
    assert bridge.is_onnx_active is False
    res = bridge.score(
        features=_sample_features(),
        amount_paise=2_000_000,
        customer_age_years=66,
        hour_ist=21,
        session=SessionSignals(on_active_call=True, call_duration_seconds=240, screen_share_active=True),
    )
    assert 0.0 <= res.score <= 1.0
    assert res.model_label == load_baseline_payer_model().model_label
    assert len(res.top_reasons) >= 1


def test_ai_payer_bridge_falls_back_cleanly_when_adapter_raises() -> None:
    bridge = AiPayerModelBridge(manifest_path="D:/nonexistent/missing.manifest.json")
    bridge._adapter = _BrokenAdapter()
    assert bridge.is_onnx_active is True
    res = bridge.score(
        features=_sample_features(),
        amount_paise=2_000_000,
        customer_age_years=66,
        hour_ist=21,
        session=SessionSignals(on_active_call=True, call_duration_seconds=240, screen_share_active=True),
    )
    assert 0.0 <= res.score <= 1.0
    assert res.model_label == load_baseline_payer_model().model_label


def test_calibrated_manifest_blocked_in_prod_authoritative_inference() -> None:
    """Verify CALIBRATED manifest is refused in prod (`require_approved=True`) and falls back to YAML."""
    manifest = (
        Path(__file__).resolve().parents[3] / "ai" / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
    )
    assert manifest.exists()
    prod_settings = make_test_settings(
        ENV="prod",
        PUBLIC_BASE_URL="https://api.prahari.example",
        CORS_ALLOWED_ORIGINS="https://app.prahari.example",
        PAYER_MODEL_PROVIDER="onnx",
        AI_MANIFEST_PATH=str(manifest),
    )
    app = create_app(prod_settings)
    fake_req = SimpleNamespace(app=app)
    model = get_payer_model(fake_req)  # type: ignore[arg-type]
    assert isinstance(model, AiPayerModelBridge)
    assert model.is_onnx_active is False
    assert model.model_label == load_baseline_payer_model().model_label
    res = model.score(
        features=_sample_features(),
        amount_paise=2_000_000,
        customer_age_years=66,
        hour_ist=21,
        session=SessionSignals(on_active_call=True, call_duration_seconds=240, screen_share_active=True),
    )
    assert 0.0 <= res.score <= 1.0
