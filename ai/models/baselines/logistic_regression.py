"""Logistic Regression tabular baseline with median imputation and standardization."""

from __future__ import annotations

import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


class LogisticRegressionBaseline:
    """Interpretable linear baseline for imbalanced binary fraud classification."""

    def __init__(self, *, random_state: int = 42, c_reg: float = 0.5) -> None:
        self.pipeline = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                (
                    "clf",
                    LogisticRegression(
                        C=c_reg,
                        class_weight="balanced",
                        max_iter=1000,
                        random_state=random_state,
                    ),
                ),
            ]
        )

    def fit(self, x_train: np.ndarray, y_train: np.ndarray) -> LogisticRegressionBaseline:
        self.pipeline.fit(x_train, y_train)
        return self

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        probs = self.pipeline.predict_proba(x)[:, 1]
        return np.asarray(probs, dtype=float)
