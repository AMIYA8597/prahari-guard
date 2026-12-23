"""Deterministic Part 1 YAML rule-based baselines wrapped for tabular DataFrame evaluation."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ai.features.mule.builder import row_to_mule_feature_vector
from ai.reproducibility import REPO_ROOT
from prahari.adapters.models.yaml_loader import load_baseline_mule_model, load_baseline_payer_model
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.scoring import SessionSignals


class PayerRulesBaseline:
    """Evaluates Part 1 BaselinePayerModel (backend/config/models/baseline_payer_v1.yaml) over DataFrames."""

    def __init__(self) -> None:
        cfg_path = REPO_ROOT / "backend" / "config" / "models" / "baseline_payer_v1.yaml"
        self._model = load_baseline_payer_model(str(cfg_path))
        self.model_label = self._model.model_label

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        scores: list[float] = []
        for row in df.itertuples(index=False):
            fs1 = FeatureSchemaFs1(
                out_count_1h=int(getattr(row, "out_count_1h", 0) or 0),
                out_sum_24h_paise=int(getattr(row, "out_sum_24h_paise", 0) or 0),
                new_payees_7d=int(getattr(row, "new_payees_7d", 0) or 0),
                payer_amount_stats_n=int(getattr(row, "payer_amount_stats_n", 0) or 0),
                payer_amount_mean_log=getattr(row, "payer_amount_mean_log", None),
                payer_amount_m2_log=getattr(row, "payer_amount_m2_log", None),
                payer_median_daily_outflow_30d_paise=getattr(
                    row, "payer_median_daily_outflow_30d_paise", None
                ),
                liquidity_event_72h=bool(getattr(row, "liquidity_event_72h", False)),
                first_time_payee=bool(getattr(row, "first_time_payee", True)),
            )
            session = SessionSignals(
                new_device=bool(getattr(row, "session_new_device", False)),
                on_active_call=bool(getattr(row, "session_on_active_call", False)),
                call_duration_seconds=int(getattr(row, "session_call_duration_seconds", 0) or 0),
                screen_share_active=bool(getattr(row, "session_screen_share_active", False)),
                remote_access_app_present=bool(getattr(row, "session_remote_access_app", False)),
            )
            res = self._model.score(
                features=fs1,
                amount_paise=int(getattr(row, "amount_paise", 0)),
                customer_age_years=None,
                hour_ist=int(getattr(row, "hour_ist", 12)),
                session=session,
            )
            scores.append(float(res.score))
        return np.asarray(scores, dtype=float)


class MuleRulesBaseline:
    """Evaluates Part 1 BaselineMuleModel (backend/config/models/baseline_mule_v1.yaml) over DataFrames."""

    def __init__(self) -> None:
        cfg_path = REPO_ROOT / "backend" / "config" / "models" / "baseline_mule_v1.yaml"
        self._model = load_baseline_mule_model(str(cfg_path))
        self.model_label = self._model.model_label

    def score_vector(self, vec: MuleFeatureVector) -> float:
        """Score one backend ``MuleFeatureVector`` exactly as the Layer-1 mule monitor does."""
        return float(self._model.score(vec).score)

    def predict_proba(self, df: pd.DataFrame) -> np.ndarray:
        scores: list[float] = []
        for rec in df.to_dict(orient="records"):
            vec = row_to_mule_feature_vector(rec)
            scores.append(float(self._model.score(vec).score))
        return np.asarray(scores, dtype=float)
