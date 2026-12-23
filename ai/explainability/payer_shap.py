"""SHAP TreeExplainer attribution & validation for the LightGBM payer model."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

import numpy as np
import shap

from ai.explainability.reason_mapper import map_feature_to_reason
from ai.schemas.explanation_schema import ReasonContributionItem


class PayerShapExplainer:
    """Computes exact finite TreeSHAP attributions and bounded top-K analyst reasons."""

    def __init__(self, booster_or_model: Any, feature_names: Sequence[str]) -> None:
        self.feature_names = tuple(feature_names)
        self._explainer = shap.TreeExplainer(booster_or_model)

    def _raw_shap_matrix(self, x: np.ndarray) -> np.ndarray:
        vals = self._explainer.shap_values(x)
        if isinstance(vals, list):
            arr = np.asarray(vals[-1], dtype=float)
        else:
            arr = np.asarray(vals, dtype=float)
            if arr.ndim == 3:
                arr = arr[:, :, -1]
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if not np.all(np.isfinite(arr)):
            msg = "Non-finite SHAP attributions encountered"
            raise ValueError(msg)
        return arr

    def global_importance(self, x_sample: np.ndarray) -> dict[str, float]:
        """Compute mean absolute SHAP importance per feature."""
        shap_mat = self._raw_shap_matrix(x_sample)
        mean_abs = np.mean(np.abs(shap_mat), axis=0)
        ordered = sorted(
            zip(self.feature_names, mean_abs.tolist(), strict=True),
            key=lambda kv: -kv[1],
        )
        return {name: float(val) for name, val in ordered}

    def explain_row(
        self,
        x_row: np.ndarray,
        *,
        top_k: int = 3,
        language: str = "en",
        only_positive_if_available: bool = True,
    ) -> list[ReasonContributionItem]:
        """Return up to `top_k` non-causal, plain-language SHAP reason items for one payment."""
        row_2d = np.asarray(x_row, dtype=np.float32)
        if row_2d.ndim == 1:
            row_2d = row_2d.reshape(1, -1)
        shap_vals = self._raw_shap_matrix(row_2d)[0]

        pairs = list(zip(self.feature_names, shap_vals.tolist(), strict=True))
        if only_positive_if_available:
            pos = [p for p in pairs if p[1] > 0.0]
            chosen_pool = pos if pos else pairs
            ordered = sorted(chosen_pool, key=lambda kv: (-abs(kv[1]), kv[0]))
        else:
            ordered = sorted(pairs, key=lambda kv: (-abs(kv[1]), kv[0]))

        reasons: list[ReasonContributionItem] = []
        seen_codes: set[str] = set()
        for fname, sval in ordered:
            code, analyst_txt, cust_txt = map_feature_to_reason(fname, language=language)
            if code in seen_codes:
                continue
            seen_codes.add(code)
            direction: Literal["INCREASED_RISK", "DECREASED_RISK"] = (
                "INCREASED_RISK" if sval >= 0.0 else "DECREASED_RISK"
            )
            reasons.append(
                ReasonContributionItem(
                    code=code,
                    direction=direction,
                    feature_name=fname,
                    attribution_value=round(float(sval), 6),
                    analyst_text=analyst_txt,
                    # Customer text describes a risk that fired; a feature that lowered the score
                    # ("you have not paid this recipient before") must not be shown as one.
                    customer_text=cust_txt if direction == "INCREASED_RISK" else None,
                )
            )
            if len(reasons) >= top_k:
                break
        return reasons
