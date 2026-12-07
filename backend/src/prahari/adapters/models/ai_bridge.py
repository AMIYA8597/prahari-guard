"""Optional Part 2 ONNX Payer model adapter with fail-closed YAML baseline fallback."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from typing import Any

import structlog

from prahari.adapters.models.yaml_loader import load_baseline_payer_model
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import (
    BaselinePayerModel,
    ModelScoreResult,
    SessionSignals,
)

_LOGGER = structlog.get_logger(__name__)
_REPO_ROOT = Path(__file__).resolve().parents[5]


class AiPayerModelBridge:
    """Bridges Part 1 `PayerRiskModel` Protocol to Part 2 `LocalPayerRiskProvider` (ONNX + SHAP)."""

    def __init__(
        self,
        *,
        manifest_path: str | None = None,
        fallback_model: BaselinePayerModel | None = None,
        require_approved: bool = False,
        timeout_ms: float = 250.0,
    ) -> None:
        self._fallback = fallback_model or load_baseline_payer_model()
        self._adapter: Any = None
        self.model_label = self._fallback.model_label

        ai_root = _REPO_ROOT / "ai"
        has_ai_pkg = importlib.util.find_spec("ai") is not None or ai_root.is_dir()
        if not has_ai_pkg:
            _LOGGER.warning("ai_payer_bridge_fallback", reason="ai_directory_missing")
            return

        if ai_root.is_dir() and str(_REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(_REPO_ROOT))

        try:
            provider_mod = importlib.import_module("ai.inference.provider")
            resolved_manifest = (
                Path(manifest_path)
                if manifest_path
                else ai_root / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
            )
            if not resolved_manifest.exists():
                _LOGGER.warning(
                    "ai_payer_bridge_fallback",
                    reason="manifest_not_found",
                    manifest_path=str(resolved_manifest),
                )
                return
            provider = provider_mod.LocalPayerRiskProvider(
                manifest_path=resolved_manifest,
                prefer_onnx=True,
                require_approved=require_approved,
                timeout_ms=timeout_ms,
            )
            if getattr(provider, "_loaded", None) is None:
                _LOGGER.warning("ai_payer_bridge_fallback", reason="provider_not_loaded")
                return
            adapter = provider_mod.Part1PayerModelAdapter(provider=provider)
            self._adapter = adapter
            self.model_label = str(adapter.model_label)
        except Exception as exc:
            _LOGGER.warning("ai_payer_bridge_init_failed", error_type=type(exc).__name__)
            self._adapter = None

    @property
    def is_onnx_active(self) -> bool:
        return self._adapter is not None

    def score(
        self,
        *,
        features: FeatureSchemaFs1,
        amount_paise: int,
        customer_age_years: int | None,
        hour_ist: int,
        session: SessionSignals,
    ) -> ModelScoreResult:
        if self._adapter is not None:
            try:
                res: ModelScoreResult = self._adapter.score(
                    features=features,
                    amount_paise=amount_paise,
                    customer_age_years=customer_age_years,
                    hour_ist=hour_ist,
                    session=session,
                )
            except Exception as exc:
                _LOGGER.warning("ai_payer_bridge_score_fallback", error_type=type(exc).__name__)
            else:
                return res
        return self._fallback.score(
            features=features,
            amount_paise=amount_paise,
            customer_age_years=customer_age_years,
            hour_ist=hour_ist,
            session=session,
        )
