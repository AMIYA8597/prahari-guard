"""Payer LightGBM model definition, monotonic constraint builder, and ONNX exporter (no pickle)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import onnxruntime as ort
from onnxmltools.convert import convert_lightgbm
from onnxmltools.convert.common.data_types import FloatTensorType

from ai.features.versioning import PAYER_MODEL_NUMERIC_FEATURES
from ai.reproducibility import sha256_bytes, sha256_file


def build_monotonic_constraints(
    feature_names: Sequence[str],
    increasing_features: Sequence[str],
) -> list[int]:
    """Return LightGBM monotone_constraints list aligned to `feature_names`."""
    inc = set(increasing_features)
    return [1 if name in inc else 0 for name in feature_names]


def _parse_int_array(value: str, field_name: str, tree_id: str) -> list[int]:
    if not value.strip():
        return []
    try:
        return [int(tok) for tok in value.split()]
    except ValueError as exc:
        msg = f"Invalid integer array {field_name} in LightGBM Tree={tree_id}"
        raise ValueError(msg) from exc


def validate_lightgbm_model_str(model_str: str, *, n_features: int) -> None:
    """Validate LightGBM text tree node/split references before parsing or TreeSHAP.

    Defense-in-depth mitigation for CVE-2026-92786 (out-of-bounds leaf_depth_ writes when
    LightGBM parses crafted child or split_feature arrays).
    """
    if n_features <= 0:
        msg = "n_features must be positive for LightGBM model validation"
        raise ValueError(msg)
    if "tree" not in model_str.splitlines()[:5]:
        msg = "Invalid LightGBM text model header"
        raise ValueError(msg)

    sections = model_str.split("\nTree=")
    header_lines = sections[0].splitlines()
    max_feature_idx = n_features - 1
    for line in header_lines:
        if line.startswith("max_feature_idx="):
            try:
                declared_max = int(line.split("=", 1)[1].strip())
            except ValueError as exc:
                msg = "Invalid max_feature_idx in LightGBM model header"
                raise ValueError(msg) from exc
            if declared_max < 0 or declared_max >= n_features:
                msg = f"LightGBM max_feature_idx={declared_max} out of range for {n_features} features"
                raise ValueError(msg)
            max_feature_idx = declared_max
            break

    tree_count = 0
    for section in sections[1:]:
        tree_count += 1
        lines = section.splitlines()
        tree_id = lines[0].strip() if lines else str(tree_count - 1)
        kv: dict[str, str] = {}
        for line in lines[1:]:
            if not line or line.startswith("end of trees"):
                break
            if "=" in line:
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip()

        if "num_leaves" not in kv:
            msg = f"LightGBM Tree={tree_id} missing num_leaves"
            raise ValueError(msg)
        try:
            num_leaves = int(kv["num_leaves"])
        except ValueError as exc:
            msg = f"LightGBM Tree={tree_id} has invalid num_leaves"
            raise ValueError(msg) from exc
        if num_leaves < 1:
            msg = f"LightGBM Tree={tree_id} has invalid num_leaves={num_leaves}"
            raise ValueError(msg)

        leaf_values = kv.get("leaf_value", "").split()
        if len(leaf_values) != num_leaves:
            msg = (
                f"LightGBM Tree={tree_id} leaf_value count {len(leaf_values)} "
                f"does not match num_leaves={num_leaves}"
            )
            raise ValueError(msg)

        n_internal = num_leaves - 1
        if n_internal == 0:
            continue

        split_feature = _parse_int_array(kv.get("split_feature", ""), "split_feature", tree_id)
        left_child = _parse_int_array(kv.get("left_child", ""), "left_child", tree_id)
        right_child = _parse_int_array(kv.get("right_child", ""), "right_child", tree_id)
        if (
            len(split_feature) != n_internal
            or len(left_child) != n_internal
            or len(right_child) != n_internal
        ):
            msg = f"LightGBM Tree={tree_id} has mismatched internal array lengths (expected {n_internal})"
            raise ValueError(msg)
        for feat_idx in split_feature:
            if feat_idx < 0 or feat_idx > max_feature_idx:
                msg = f"LightGBM Tree={tree_id} split_feature={feat_idx} out of bounds [0, {max_feature_idx}]"
                raise ValueError(msg)

        seen_internal: set[int] = set()
        seen_leaves: set[int] = set()
        stack: list[int] = [0]
        while stack:
            node = stack.pop()
            if node in seen_internal:
                msg = f"LightGBM Tree={tree_id} contains cycle or shared internal node {node}"
                raise ValueError(msg)
            seen_internal.add(node)
            for child in (left_child[node], right_child[node]):
                if child < 0:
                    leaf_idx = -child - 1
                    if leaf_idx < 0 or leaf_idx >= num_leaves:
                        msg = f"LightGBM Tree={tree_id} leaf child {child} out of bounds"
                        raise ValueError(msg)
                    if leaf_idx in seen_leaves:
                        msg = f"LightGBM Tree={tree_id} references leaf {child} more than once"
                        raise ValueError(msg)
                    seen_leaves.add(leaf_idx)
                elif child >= n_internal:
                    msg = (
                        f"LightGBM Tree={tree_id} internal child {child} out of bounds [0, {n_internal - 1}]"
                    )
                    raise ValueError(msg)
                else:
                    stack.append(child)

        if len(seen_internal) != n_internal or len(seen_leaves) != num_leaves:
            msg = f"LightGBM Tree={tree_id} contains unreachable internal or leaf nodes"
            raise ValueError(msg)

    if tree_count == 0:
        msg = "LightGBM model_str contains no trees"
        raise ValueError(msg)


class PayerLightGBMModel:
    """LightGBM payer APP classifier with optional monotonic constraints and ONNX export."""

    def __init__(
        self,
        *,
        feature_names: Sequence[str] = PAYER_MODEL_NUMERIC_FEATURES,
        params: dict[str, Any] | None = None,
        monotone_increasing: Sequence[str] = (),
        random_state: int = 42,
    ) -> None:
        self.feature_names = tuple(feature_names)
        self.random_state = random_state
        p = dict(params or {})
        constraints = (
            build_monotonic_constraints(self.feature_names, monotone_increasing)
            if monotone_increasing
            else None
        )
        self.clf = lgb.LGBMClassifier(
            objective="binary",
            # Early stopping must watch PR-AUC only: with scale_pos_weight the default
            # binary_logloss worsens from the first tree and stopped training at iteration 1.
            metric=str(p.get("metric", "average_precision")),
            n_estimators=int(p.get("n_estimators", 300)),
            learning_rate=float(p.get("learning_rate", 0.05)),
            num_leaves=int(p.get("num_leaves", 31)),
            max_depth=int(p.get("max_depth", 6)),
            min_child_samples=int(p.get("min_child_samples", 25)),
            subsample=float(p.get("subsample", 0.85)),
            subsample_freq=1,
            colsample_bytree=float(p.get("colsample_bytree", 0.85)),
            reg_alpha=float(p.get("reg_alpha", 0.5)),
            reg_lambda=float(p.get("reg_lambda", 1.0)),
            scale_pos_weight=float(p.get("scale_pos_weight", 1.0)),
            monotone_constraints=constraints,
            random_state=random_state,
            n_jobs=int(p.get("n_jobs", 4)),
            # Bit-identical retraining for the same data, seed and thread count.
            deterministic=True,
            force_col_wise=True,
            verbose=-1,
        )
        self._early_stopping_rounds = int(p.get("early_stopping_rounds", 30))
        self._booster: lgb.Booster | None = None

    @property
    def booster(self) -> lgb.Booster:
        return self._booster if self._booster is not None else self.clf.booster_

    def fit(
        self,
        x_train: np.ndarray,
        y_train: np.ndarray,
        *,
        x_val: np.ndarray,
        y_val: np.ndarray,
    ) -> PayerLightGBMModel:
        self._booster = None
        self.clf.fit(
            np.asarray(x_train, dtype=np.float32),
            y_train,
            eval_set=[(np.asarray(x_val, dtype=np.float32), y_val)],
            callbacks=[
                lgb.early_stopping(self._early_stopping_rounds, first_metric_only=True, verbose=False)
            ],
        )
        return self

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        arr = np.asarray(x, dtype=np.float32)
        if self._booster is not None:
            probs = np.asarray(self._booster.predict(arr), dtype=float)
        else:
            probs = np.asarray(self.clf.predict_proba(arr), dtype=float)[:, 1]
        return np.clip(probs, 0.0, 1.0)

    def save(self, path: str | Path) -> tuple[Path, str]:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": "prahari-lgbm-v1",
            "feature_names": list(self.feature_names),
            "random_state": int(self.random_state),
            "model_str": self.booster.model_to_string(),
        }
        out.write_text(json.dumps(payload), encoding="utf-8")
        return out, sha256_file(out)

    @classmethod
    def load(cls, path: str | Path, *, expected_sha256: str | None = None) -> PayerLightGBMModel:
        p = Path(path)
        if expected_sha256 is None:
            msg = f"SHA-256 checksum is required when loading payer model artifact {p}"
            raise ValueError(msg)
        data = p.read_bytes()  # hash and parse the same bytes (no swap between check and load)
        if sha256_bytes(data) != expected_sha256:
            msg = f"Model artifact checksum mismatch for {p}"
            raise ValueError(msg)
        raw = json.loads(data.decode("utf-8"))
        if not isinstance(raw, dict) or raw.get("format") != "prahari-lgbm-v1":
            msg = f"Unsupported payer model format in {p}"
            raise TypeError(msg)
        feature_names = tuple(raw["feature_names"])
        model_str = str(raw["model_str"])
        validate_lightgbm_model_str(model_str, n_features=len(feature_names))
        instance = cls(
            feature_names=feature_names,
            random_state=int(raw.get("random_state", 42)),
        )
        instance._booster = lgb.Booster(model_str=model_str)
        return instance

    def export_onnx(
        self,
        onnx_path: str | Path,
        *,
        verify_batch: np.ndarray,
        max_abs_tol: float = 1e-3,
    ) -> tuple[Path, str, float]:
        """Export LightGBM classifier to ONNX and verify output parity against native model."""
        out = Path(onnx_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        initial_type = [("float_input", FloatTensorType([None, len(self.feature_names)]))]
        onnx_model = convert_lightgbm(
            self.clf,
            initial_types=initial_type,
            target_opset=15,
            zipmap=False,
        )
        out.write_bytes(onnx_model.SerializeToString())

        sess = ort.InferenceSession(str(out), providers=["CPUExecutionProvider"])
        inp_name = sess.get_inputs()[0].name
        batch_f32 = np.asarray(verify_batch, dtype=np.float32)
        ort_outs = sess.run(None, {inp_name: batch_f32})
        ort_probs = np.asarray(ort_outs[1], dtype=float)[:, 1]
        native_probs = self.predict_proba(batch_f32)
        max_diff = float(np.max(np.abs(ort_probs - native_probs)))
        if max_diff > max_abs_tol:
            msg = f"ONNX parity verification failed: max_abs_diff={max_diff:.6f} > {max_abs_tol}"
            raise ValueError(msg)
        return out, sha256_file(out), max_diff
