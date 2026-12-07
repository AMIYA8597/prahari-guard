"""Unified versioned ProbabilityCalibrator with safe JSON persistence (no pickle)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
from sklearn.metrics import brier_score_loss

from ai.calibration.evaluation import expected_calibration_error
from ai.calibration.isotonic import apply_isotonic, fit_isotonic_calibrator
from ai.calibration.sigmoid import apply_sigmoid, fit_sigmoid_calibrator
from ai.reproducibility import sha256_file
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
        if sha256_file(p) != expected_sha256:
            msg = f"Calibrator checksum mismatch for {p}"
            raise ValueError(msg)
        raw = json.loads(p.read_text(encoding="utf-8"))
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


def fit_and_compare_calibrators(
    *,
    raw_cal: np.ndarray,
    y_cal: np.ndarray,
    model_version: str,
    dataset_version: str,
    calibrator_version: str,
    save_path: str | Path | None = None,
) -> tuple[ProbabilityCalibrator, CalibrationMetadata, dict[str, dict[str, float]]]:
    """Fit both isotonic and sigmoid on the dedicated calibration slice and select lowest Brier score."""
    yt = np.asarray(y_cal, dtype=int)
    rs = np.clip(np.asarray(raw_cal, dtype=float), 0.0, 1.0)

    comparison: dict[str, dict[str, float]] = {
        "uncalibrated": {
            "brier": float(brier_score_loss(yt, rs)),
            "ece": expected_calibration_error(yt, rs),
        }
    }

    if len(np.unique(yt)) < 2 or len(yt) < 20:
        cal = ProbabilityCalibrator(
            method="none",
            calibrator_version=calibrator_version,
            model_version=model_version,
            fitted_model=None,
        )
        meta = CalibrationMetadata(
            calibrator_version=calibrator_version,
            method="none",
            calibration_dataset=dataset_version,
            calibration_timestamp=datetime.now(UTC),
            brier_score=comparison["uncalibrated"]["brier"],
            ece=comparison["uncalibrated"]["ece"],
        )
        return cal, meta, comparison

    iso = fit_isotonic_calibrator(rs, yt)
    iso_p = apply_isotonic(iso, rs)
    comparison["isotonic"] = {
        "brier": float(brier_score_loss(yt, iso_p)),
        "ece": expected_calibration_error(yt, iso_p),
    }

    sig = fit_sigmoid_calibrator(rs, yt)
    sig_p = apply_sigmoid(sig, rs)
    comparison["sigmoid"] = {
        "brier": float(brier_score_loss(yt, sig_p)),
        "ece": expected_calibration_error(yt, sig_p),
    }

    best_method: Literal["isotonic", "sigmoid"] = (
        "isotonic" if comparison["isotonic"]["brier"] <= comparison["sigmoid"]["brier"] else "sigmoid"
    )
    fitted = iso if best_method == "isotonic" else sig
    best_p = iso_p if best_method == "isotonic" else sig_p

    cal = ProbabilityCalibrator(
        method=best_method,
        calibrator_version=calibrator_version,
        model_version=model_version,
        fitted_model=fitted,
    )
    saved_path: str | None = None
    saved_sha: str | None = None
    if save_path is not None:
        p, saved_sha = cal.save(save_path)
        saved_path = str(p)

    meta = CalibrationMetadata(
        calibrator_version=calibrator_version,
        method=best_method,
        calibration_dataset=dataset_version,
        calibration_timestamp=datetime.now(UTC),
        brier_score=float(brier_score_loss(yt, best_p)),
        ece=expected_calibration_error(yt, best_p),
        calibrator_artifact_path=saved_path,
        calibrator_sha256=saved_sha,
    )
    return cal, meta, comparison
