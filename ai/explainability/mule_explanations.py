"""Mule XGBoost TreeSHAP explanations mapped to analyst-facing reason codes."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

import numpy as np
import shap

from ai.schemas.explanation_schema import ReasonContributionItem

MULE_REASON_MAP: dict[str, tuple[str, str]] = {
    "pass_through_ratio_1h": (
        "PAYEE_PASS_THROUGH_FAST",
        "High fraction of incoming funds moved out within 1 hour.",
    ),
    "median_dwell_minutes": (
        "PAYEE_SHORT_DWELL",
        "Short median holding duration between incoming credits and outgoing debits.",
    ),
    "distinct_payers_24h": (
        "PAYEE_FAN_IN_HIGH",
        "Elevated number of distinct incoming senders in the 24-hour window.",
    ),
    "distinct_payer_banks_24h": (
        "PAYEE_MULTI_BANK_FAN_IN",
        "Incoming transfers originated across multiple sending institutions.",
    ),
    "declared_ratio_30d": (
        "DECLARED_PROFILE_MISMATCH",
        "30-day incoming volume exceeds declared monthly profile expectation.",
    ),
    "account_age_days": (
        "PAYEE_ACCOUNT_YOUNG",
        "Short account tenure relative to observed transaction activity.",
    ),
    "dormant_reactivated": (
        "PAYEE_DORMANT_REACTIVATED",
        "Previously dormant account exhibited sudden burst activity.",
    ),
    "new_device_before_burst": (
        "NEW_DEVICE_BEFORE_BURST",
        "New device observation preceded the transaction burst.",
    ),
    "graph_shared_device_degree": (
        "SHARED_DEVICE_SIGNAL",
        "Account shares a device identifier with other accounts in the graph snapshot.",
    ),
    "graph_shared_mobile_degree": (
        "SHARED_MOBILE_SIGNAL",
        "Account shares a pseudonymous mobile identifier with other accounts.",
    ),
}


class MuleShapExplainer:
    """Computes bounded SHAP feature attributions for MuleXGBoostModel."""

    def __init__(self, xgb_clf: Any, feature_names: Sequence[str]) -> None:
        self.feature_names = tuple(feature_names)
        self._explainer = shap.TreeExplainer(xgb_clf)

    def explain_row(self, x_row: np.ndarray, *, top_k: int = 3) -> list[ReasonContributionItem]:
        arr = np.asarray(x_row, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        vals = self._explainer.shap_values(arr)
        sv = np.asarray(vals[-1] if isinstance(vals, list) else vals, dtype=float)
        if sv.ndim == 2:
            sv = sv[0]
        if not np.all(np.isfinite(sv)):
            msg = "Non-finite mule SHAP attributions encountered"
            raise ValueError(msg)

        pairs = sorted(
            zip(self.feature_names, sv.tolist(), strict=True),
            key=lambda kv: (-abs(kv[1]), kv[0]),
        )
        out: list[ReasonContributionItem] = []
        seen: set[str] = set()
        for fname, sval in pairs:
            if fname.startswith(("emb_", "gat_emb_", "gnn_")):
                # gnn_*_score: out-of-fold GraphSAGE/GAT score stacked by the hybrid model.
                code = "GRAPH_EMBEDDING_PATTERN"
                txt = "Graph neighbourhood model (GNN) pattern contributed to account risk score."
            else:
                code, txt = MULE_REASON_MAP.get(
                    fname,
                    (f"MULE_{fname.upper()}", f"Account metric {fname} deviated from baseline."),
                )
            if code in seen:
                continue
            seen.add(code)
            direction: Literal["INCREASED_RISK", "DECREASED_RISK"] = (
                "INCREASED_RISK" if sval >= 0.0 else "DECREASED_RISK"
            )
            out.append(
                ReasonContributionItem(
                    code=code,
                    direction=direction,
                    feature_name=fname,
                    attribution_value=round(float(sval), 6),
                    analyst_text=txt,
                )
            )
            if len(out) >= top_k:
                break
        return out
