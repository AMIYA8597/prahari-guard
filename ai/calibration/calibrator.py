"""Unified versioned ProbabilityCalibrator with safe JSON persistence (no pickle)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
from sklearn.metrics import brier_score_loss
from sklearn.model_selection import StratifiedKFold

from ai.calibration.evaluation import expected_calibration_error
from ai.calibration.isotonic import apply_isotonic, fit_isotonic_calibrator
from ai.calibration.sigmoid import apply_sigmoid, fit_sigmoid_calibrator
from ai.reproducibility import portable_artifact_ref, sha256_bytes, sha256_file
from ai.schemas.model_schema import CalibrationMetadata


@dataclass(slots=True)
class ProbabilityCalibrator:
    method: Literal["isotonic", "sigmoid", "none"]
    calibrator_version: str
    model_version: str
    fitted_model: Any
    x_thresholds: tuple[float, ...] = ()
    y_thresholds: tuple[float, ...] = ()
    coef: float | None = None
    intercept: float | None = None

    def predict_proba(self, raw_scores: np.ndarray) -> np.ndarray:
        arr = np.clip(np.asarray(raw_scores, dtype=float), 0.0, 1.0)
        if self.method == "isotonic":
            if self.fitted_model is not None:
                return apply_isotonic(self.fitted_model, arr)
            x = np.asarray(self.x_thresholds, dtype=float)
            y = np.asarray(self.y_thresholds, dtype=float)
            return np.clip(np.interp(arr, x, y), 0.0, 1.0)
        if self.method == "sigmoid":
            if self.fitted_model is not None:
                return apply_sigmoid(self.fitted_model, arr)
            clipped = np.clip(arr, 1e-6, 1.0 - 1e-6)
            logits = np.log(clipped / (1.0 - clipped))
            z = (self.intercept or 0.0) + (self.coef or 0.0) * logits
            probs = 1.0 / (1.0 + np.exp(-np.clip(z, -60.0, 60.0)))
            return np.clip(np.asarray(probs, dtype=float), 0.0, 1.0)
        return arr

    def save(self, path: str | Path) -> tuple[Path, str]:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {
            "format": "prahari-calibrator-v1",
            "method": self.method,
            "calibrator_version": self.calibrator_version,
            "model_version": self.model_version,
        }
        if self.method == "isotonic":
            if self.fitted_model is not None:
                x_vals = [float(v) for v in self.fitted_model.X_thresholds_]
                y_vals = [float(v) for v in self.fitted_model.y_thresholds_]
            else:
                x_vals = list(self.x_thresholds)
                y_vals = list(self.y_thresholds)
            payload["x_thresholds"] = x_vals
            payload["y_thresholds"] = y_vals
        elif self.method == "sigmoid":
            if self.fitted_model is not None:
                payload["coef"] = float(self.fitted_model.coef_[0][0])
                payload["intercept"] = float(self.fitted_model.intercept_[0])
            else:
                payload["coef"] = float(self.coef or 0.0)
                payload["intercept"] = float(self.intercept or 0.0)

        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return out, sha256_file(out)

    @classmethod
    def load(cls, path: str | Path, *, expected_sha256: str | None = None) -> ProbabilityCalibrator:
        p = Path(path)
        if expected_sha256 is None:
            msg = f"SHA-256 checksum is required when loading calibrator artifact {p}"
            raise ValueError(msg)
        data = p.read_bytes()  # hash and parse the same bytes (no swap between check and load)
        if sha256_bytes(data) != expected_sha256:
            msg = f"Calibrator checksum mismatch for {p}"
            raise ValueError(msg)
        raw = json.loads(data.decode("utf-8"))
        if not isinstance(raw, dict) or raw.get("format") != "prahari-calibrator-v1":
            msg = f"Unsupported calibrator format in {p}"
            raise TypeError(msg)
        method = raw["method"]
        if method not in ("isotonic", "sigmoid", "none"):
            msg = f"Invalid calibration method {method!r} in {p}"
            raise ValueError(msg)
        return cls(
            method=method,
            calibrator_version=str(raw["calibrator_version"]),
            model_version=str(raw["model_version"]),
            fitted_model=None,
            x_thresholds=tuple(float(v) for v in raw.get("x_thresholds", ())),
            y_thresholds=tuple(float(v) for v in raw.get("y_thresholds", ())),
            coef=float(raw["coef"]) if "coef" in raw else None,
            intercept=float(raw["intercept"]) if "intercept" in raw else None,
        )


_MIN_CAL_ROWS = 20
_MAX_CAL_FOLDS = 5


def _score(y: np.ndarray, p: np.ndarray) -> dict[str, float]:
    return {"brier": float(brier_score_loss(y, p)), "ece": expected_calibration_error(y, p)}


def _out_of_fold(rs: np.ndarray, yt: np.ndarray, *, seed: int) -> dict[str, np.ndarray]:
    """Isotonic and sigmoid predictions for every calibration row from a model that never saw it."""
    n_splits = int(min(_MAX_CAL_FOLDS, np.sum(yt == 1), np.sum(yt == 0)))
    folds = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    oof = {"isotonic": np.zeros(len(yt)), "sigmoid": np.zeros(len(yt))}
    for fit_idx, held_idx in folds.split(rs, yt):
        oof["isotonic"][held_idx] = apply_isotonic(
            fit_isotonic_calibrator(rs[fit_idx], yt[fit_idx]), rs[held_idx]
        )
        oof["sigmoid"][held_idx] = apply_sigmoid(
            fit_sigmoid_calibrator(rs[fit_idx], yt[fit_idx]), rs[held_idx]
        )
    return oof


def fit_and_compare_calibrators(
    *,
    raw_cal: np.ndarray,
    y_cal: np.ndarray,
    model_version: str,
    dataset_version: str,
    calibrator_version: str,
    save_path: str | Path | None = None,
    raw_holdout: np.ndarray | None = None,
    y_holdout: np.ndarray | None = None,
    holdout_name: str = "holdout",
    seed: int = 42,
) -> tuple[ProbabilityCalibrator, CalibrationMetadata, dict[str, dict[str, float]]]:
    """Choose isotonic vs sigmoid without scoring any row the candidate was fitted on.

    The method is selected on *out-of-fold* Brier score over the calibration split (stratified
    K-fold), then refitted on the whole split. The reported Brier/ECE come from
    ``raw_holdout``/``y_holdout`` when given (a split the calibrator never saw), otherwise from
    the out-of-fold predictions. In-sample isotonic scores are not used: isotonic regression
    memorises its fitting rows, so its in-sample ECE is ~0 by construction.
    """
    yt = np.asarray(y_cal, dtype=int)
    rs = np.clip(np.asarray(raw_cal, dtype=float), 0.0, 1.0)
    has_holdout = raw_holdout is not None and y_holdout is not None
    yh = np.asarray(y_holdout, dtype=int) if has_holdout else np.zeros(0, dtype=int)
    rh = np.clip(np.asarray(raw_holdout, dtype=float), 0.0, 1.0) if has_holdout else np.zeros(0)

    comparison: dict[str, dict[str, float]] = {"uncalibrated_cal": _score(yt, rs)}
    if has_holdout and len(yh) > 0:
        comparison[f"uncalibrated_{holdout_name}"] = _score(yh, rh)

    too_small = (
        len(yt) < _MIN_CAL_ROWS or int(np.sum(yt == 1)) < 2 or int(np.sum(yt == 0)) < 2
    )  # need 2 per class for K-fold
    if too_small:
        cal = ProbabilityCalibrator(
            method="none",
            calibrator_version=calibrator_version,
            model_version=model_version,
            fitted_model=None,
        )
        report = comparison.get(f"uncalibrated_{holdout_name}", comparison["uncalibrated_cal"])
        meta = CalibrationMetadata(
            calibrator_version=calibrator_version,
            method="none",
            calibration_dataset=dataset_version,
            calibration_timestamp=datetime.now(UTC),
            brier_score=report["brier"],
            ece=report["ece"],
            evaluation_split=f"holdout:{holdout_name}"
            if has_holdout
            else "calibration_in_sample_uncalibrated",
        )
        return cal, meta, comparison

    oof = _out_of_fold(rs, yt, seed=seed)
    comparison["isotonic_oof"] = _score(yt, oof["isotonic"])
    comparison["sigmoid_oof"] = _score(yt, oof["sigmoid"])
    best_method: Literal["isotonic", "sigmoid"] = (
        "isotonic" if comparison["isotonic_oof"]["brier"] <= comparison["sigmoid_oof"]["brier"] else "sigmoid"
    )
    fitted = fit_isotonic_calibrator(rs, yt) if best_method == "isotonic" else fit_sigmoid_calibrator(rs, yt)
    cal = ProbabilityCalibrator(
        method=best_method,
        calibrator_version=calibrator_version,
        model_version=model_version,
        fitted_model=fitted,
    )

    if has_holdout and len(yh) > 0:
        comparison[f"{best_method}_{holdout_name}"] = _score(yh, cal.predict_proba(rh))
        reported = comparison[f"{best_method}_{holdout_name}"]
        evaluation_split = f"holdout:{holdout_name}"
    else:
        reported = comparison[f"{best_method}_oof"]
        evaluation_split = "calibration_out_of_fold"

    saved_path: str | None = None
    saved_sha: str | None = None
    if save_path is not None:
        p, saved_sha = cal.save(save_path)
        saved_path = portable_artifact_ref(p)

    meta = CalibrationMetadata(
        calibrator_version=calibrator_version,
        method=best_method,
        calibration_dataset=dataset_version,
        calibration_timestamp=datetime.now(UTC),
        brier_score=reported["brier"],
        ece=reported["ece"],
        evaluation_split=evaluation_split,
        calibrator_artifact_path=saved_path,
        calibrator_sha256=saved_sha,
    )
    return cal, meta, comparison
