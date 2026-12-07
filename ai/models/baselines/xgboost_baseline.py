"""XGBoost tabular baseline wrapper for payer & mule benchmark ladders."""

from __future__ import annotations

import numpy as np
from xgboost import XGBClassifier


class XGBoostTabularBaseline:
    """Controlled XGBoost baseline with imbalance scaling and early stopping."""

    def __init__(
        self,
        *,
        random_state: int = 42,
        n_estimators: int = 200,
        max_depth: int = 5,
        learning_rate: float = 0.05,
        scale_pos_weight: float = 1.0,
    ) -> None:
        self.clf = XGBClassifier(
            n_estimators=n_estimators,
            max_depth=max_depth,
            learning_rate=learning_rate,
            subsample=0.85,
            colsample_bytree=0.85,
            reg_alpha=0.5,
            reg_lambda=1.5,
            scale_pos_weight=scale_pos_weight,
            eval_metric="aucpr",
            early_stopping_rounds=25,
            tree_method="hist",
            random_state=random_state,
            n_jobs=4,
        )

    def fit(
        self,
        x_train: np.ndarray,
        y_train: np.ndarray,
        *,
        x_val: np.ndarray,
        y_val: np.ndarray,
    ) -> XGBoostTabularBaseline:
        self.clf.fit(
            x_train,
            y_train,
            eval_set=[(x_val, y_val)],
            verbose=False,
        )
        return self

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        probs = self.clf.predict_proba(x)[:, 1]
        return np.asarray(probs, dtype=float)
