"""Optional Part 2 ONNX Payer model adapter with fail-closed YAML baseline fallback."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import structlog

from prahari.adapters.models.yaml_loader import load_baseline_payer_model
from prahari.core.ai_runtime import locate_ai_package
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import (
    BaselinePayerModel,
    ModelScoreResult,
    SessionSignals,
)

_LOGGER = structlog.get_logger(__name__)


class AiModelUnavailableError(RuntimeError):
    """The ONNX payer model was required (strict mode) but could not be loaded."""


class AiPayerModelBridge:
    """Bridges Part 1 `PayerRiskModel` Protocol to Part 2 `LocalPayerRiskProvider` (ONNX + SHAP).

    Non-strict (dev/test): any load problem logs a warning and scoring uses the YAML baseline.
    Strict (prod): a missing package/manifest, checksum mismatch or unapproved model raises
    ``AiModelUnavailableError`` so the service refuses to start instead of silently serving
    a different model than the one configured.
    """

    def __init__(
        self,
        *,
        manifest_path: str | None = None,
        fallback_model: BaselinePayerModel | None = None,
        require_approved: bool = False,
        timeout_ms: float = 250.0,
        strict: bool = False,
    ) -> None:
        self._fallback = fallback_model or load_baseline_payer_model()
        self._adapter: Any = None
        self._strict = strict
        self.model_label = self._fallback.model_label
        self.unavailable_reason: str | None = None

        ai_root = locate_ai_package()
        if ai_root is None:
            self._fall_back("ai_package_missing")
            return
        resolved_manifest = (
            Path(manifest_path)
            if manifest_path
            else ai_root / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
        )
        if not resolved_manifest.exists():
            self._fall_back("manifest_not_found", manifest_path=str(resolved_manifest))
            return
        try:
            provider_mod = importlib.import_module("ai.inference.provider")
        except ImportError as exc:
            # The `ai` source is present but its inference deps (onnxruntime, numpy, ...) are not.
            self._fall_back("ai_dependencies_missing", error_type=type(exc).__name__)
            return
        try:
            provider = provider_mod.LocalPayerRiskProvider(
                manifest_path=resolved_manifest,
                prefer_onnx=True,
                require_approved=require_approved,
                timeout_ms=timeout_ms,
            )
        except Exception as exc:
            self._fall_back("provider_init_failed", error_type=type(exc).__name__)
            return
        if getattr(provider, "_loaded", None) is None:
            # Checksum mismatches and unapproved manifests land here (the provider records why).
            self._fall_back("provider_not_loaded", detail=str(getattr(provider, "_load_error", ""))[:200])
            return
        adapter = provider_mod.Part1PayerModelAdapter(provider=provider)
        self._adapter = adapter
        self.model_label = str(adapter.model_label)

    def _fall_back(self, reason: str, **fields: str) -> None:
        self.unavailable_reason = reason
        if self._strict:
            msg = f"ONNX payer model unavailable: {reason}"
            raise AiModelUnavailableError(msg)
        _LOGGER.warning("ai_payer_bridge_fallback", reason=reason, **fields)

    @property
    def is_onnx_active(self) -> bool:
        return self._adapter is not None

    @property
    def is_blocking(self) -> bool:
        """True when scoring runs CPU-bound ONNX inference (callers offload it to a thread)."""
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
