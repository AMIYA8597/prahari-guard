"""CLI script to verify ONNX export & numerical equivalence for trained PRAHARI models."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ai.features.payer.builder import build_offline_payer_feature_dataset, extract_payer_feature_matrix
from ai.features.versioning import PAYER_MODEL_NUMERIC_FEATURES
from ai.inference.loader import LoadedPayerArtifact, load_payer_artifact
from ai.reproducibility import AI_ROOT, portable_artifact_ref
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset

PARITY_TOLERANCE = 1e-4
_REAL_ROWS = 512


def real_feature_rows(n_rows: int = _REAL_ROWS, seed: int = 4242) -> np.ndarray:
    """Serving-parity feature rows (with their real NaN/None patterns) from a fresh ScamWorld draw.

    Random N(0,1) inputs never hit missing values, large paise magnitudes or exact split
    boundaries; real rows do, which is where converter bugs show up.
    """
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=seed, num_accounts=200, num_days=14))
    feats = build_offline_payer_feature_dataset(
        ds.transactions_df, ds.accounts_df, include_payee_risk_snapshot=True, serving_parity=True
    )
    x = extract_payer_feature_matrix(feats)
    idx = np.random.default_rng(seed).choice(len(x), size=min(n_rows, len(x)), replace=False)
    return x[np.sort(idx)]


def _max_diff(loaded: LoadedPayerArtifact, rows: np.ndarray) -> float:
    worst = 0.0
    for row in rows:
        native_p = float(loaded.native_model.predict_proba(row.reshape(1, -1))[0])
        onnx_p = float(loaded.predict_raw(row.reshape(1, -1)))
        worst = max(worst, abs(native_p - onnx_p))
    return worst


def export_and_verify_payer(manifest_path: Path | None = None) -> dict[str, object]:
    m_path = manifest_path or (AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json")
    loaded = load_payer_artifact(m_path, prefer_onnx=True, require_approved=False, warmup=True)

    rng = np.random.default_rng(7)
    sample = rng.normal(0.0, 1.0, size=(32, len(PAYER_MODEL_NUMERIC_FEATURES))).astype(np.float32)
    if loaded.onnx_session is None:
        onnx_out = AI_ROOT / "artifacts" / "models" / f"{loaded.manifest.model_version}.onnx"
        onnx_path, onnx_sha, _ = loaded.native_model.export_onnx(onnx_out, verify_batch=sample)
        updated = loaded.manifest.model_copy(
            update={"onnx_artifact_path": portable_artifact_ref(onnx_path), "onnx_artifact_sha256": onnx_sha}
        )
        m_path.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
        loaded = load_payer_artifact(m_path, prefer_onnx=True, require_approved=False, warmup=True)

    real = real_feature_rows()
    random_diff = _max_diff(loaded, sample)
    real_diff = _max_diff(loaded, real)
    max_diff = max(random_diff, real_diff)
    return {
        "model_version": loaded.manifest.model_version,
        "onnx_artifact_path": loaded.manifest.onnx_artifact_path,
        "onnx_artifact_sha256": loaded.manifest.onnx_artifact_sha256,
        "random_rows": len(sample),
        "random_max_abs_diff": random_diff,
        "real_rows": len(real),
        "real_rows_with_missing": int(np.sum(np.isnan(real).any(axis=1))),
        "real_max_abs_diff": real_diff,
        "max_abs_diff": max_diff,
        "tolerance": PARITY_TOLERANCE,
        "parity_ok": max_diff < PARITY_TOLERANCE,
    }


def main() -> int:
    summary = export_and_verify_payer()
    out_path = AI_ROOT / "artifacts" / "reports" / "onnx_export_verification.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["parity_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
