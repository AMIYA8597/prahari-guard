"""XGBoost tabular & hybrid mule classifier with safe JSON persistence (no pickle)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from ai.features.versioning import MULE_MODEL_TABULAR_FEATURES
from ai.reproducibility import sha256_bytes, sha256_file


def extract_mule_feature_matrix(
    df: pd.DataFrame,
    feature_columns: Sequence[str] = MULE_MODEL_TABULAR_FEATURES,
) -> np.ndarray:
    """Convert account-level mule DataFrame into float32 feature matrix."""
    cols: list[np.ndarray] = []
    for name in feature_columns:
        arr = (
            pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=np.float32)
            if name in df.columns
            else np.full(len(df), np.nan, dtype=np.float32)
        )
        cols.append(arr)
    return np.column_stack(cols)


class MuleXGBoostModel:
    """XGBoost mule classifier supporting tabular, graph-stat, and GNN-embedding feature sets."""

    def __init__(
        self,
        *,
        feature_names: Sequence[str] = MULE_MODEL_TABULAR_FEATURES,
        params: dict[str, Any] | None = None,
        random_state: int = 42,
    ) -> None:
        self.feature_names = tuple(feature_names)
        self.random_state = random_state
        p = dict(params or {})
        self.clf = XGBClassifier(
            objective="binary:logistic",
            eval_metric="aucpr",
            n_estimators=int(p.get("n_estimators", 250)),
            learning_rate=float(p.get("learning_rate", 0.05)),
            max_depth=int(p.get("max_depth", 5)),
            min_child_weight=float(p.get("min_child_weight", 3)),
            subsample=float(p.get("subsample", 0.85)),
            colsample_bytree=float(p.get("colsample_bytree", 0.85)),
            reg_alpha=float(p.get("reg_alpha", 0.5)),
            reg_lambda=float(p.get("reg_lambda", 1.5)),
            scale_pos_weight=float(p.get("scale_pos_weight", 1.0)),
            early_stopping_rounds=int(p.get("early_stopping_rounds", 25)),
            tree_method="hist",
            random_state=random_state,
            n_jobs=int(p.get("n_jobs", 4)),
        )

    def fit(
        self,
        x_train: np.ndarray,
        y_train: np.ndarray,
        *,
        x_val: np.ndarray,
        y_val: np.ndarray,
    ) -> MuleXGBoostModel:
        self.clf.fit(
            np.asarray(x_train, dtype=np.float32),
            y_train,
            eval_set=[(np.asarray(x_val, dtype=np.float32), y_val)],
            verbose=False,
        )
        return self

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        probs = self.clf.predict_proba(np.asarray(x, dtype=np.float32))[:, 1]
        return np.clip(np.asarray(probs, dtype=float), 0.0, 1.0)

    def save(self, path: str | Path) -> tuple[Path, str]:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.clf.get_booster().set_attr(
            prahari_feature_names=json.dumps(list(self.feature_names)),
            prahari_random_state=str(self.random_state),
        )
        self.clf.save_model(str(out))
        return out, sha256_file(out)

    @classmethod
    def load(cls, path: str | Path, *, expected_sha256: str | None = None) -> MuleXGBoostModel:
        p = Path(path)
        if expected_sha256 is None:
            msg = f"SHA-256 checksum is required when loading mule model artifact {p}"
            raise ValueError(msg)
        data = p.read_bytes()  # hash and load the same bytes (no swap between check and load)
        if sha256_bytes(data) != expected_sha256:
            msg = f"Mule model checksum mismatch for {p}"
            raise ValueError(msg)
        clf = XGBClassifier()
        clf.load_model(bytearray(data))
        booster = clf.get_booster()
        raw_feats = booster.attr("prahari_feature_names")
        if not raw_feats:
            # Guessing the tabular schema would silently mis-assign columns for hybrid artifacts.
            msg = f"Mule model artifact {p} has no prahari_feature_names attribute"
            raise ValueError(msg)
        feats = tuple(str(f) for f in json.loads(raw_feats))
        if booster.num_features() != len(feats):
            msg = f"Mule model {p} expects {booster.num_features()} features but declares {len(feats)}"
            raise ValueError(msg)
        raw_seed = booster.attr("prahari_random_state")
        instance = cls(feature_names=feats, random_state=int(raw_seed) if raw_seed else 42)
        instance.clf = clf
        return instance
