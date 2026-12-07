"""CLI script to verify ONNX export & numerical equivalence for trained PRAHARI models."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ai.features.versioning import PAYER_MODEL_NUMERIC_FEATURES
from ai.inference.loader import load_payer_artifact
from ai.reproducibility import AI_ROOT


def export_and_verify_payer(manifest_path: Path | None = None) -> dict[str, object]:
    m_path = manifest_path or (AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json")
    loaded = load_payer_artifact(m_path, prefer_onnx=True, require_approved=False, warmup=True)

    rng = np.random.default_rng(7)
    sample = rng.normal(0.0, 1.0, size=(32, len(PAYER_MODEL_NUMERIC_FEATURES))).astype(np.float32)
    if loaded.onnx_session is None:
        onnx_out = AI_ROOT / "artifacts" / "models" / f"{loaded.manifest.model_version}.onnx"
        onnx_path, onnx_sha, _ = loaded.native_model.export_onnx(onnx_out, verify_batch=sample)
        updated = loaded.manifest.model_copy(
            update={"onnx_artifact_path": str(onnx_path), "onnx_artifact_sha256": onnx_sha}
        )
        m_path.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
        loaded = load_payer_artifact(m_path, prefer_onnx=True, require_approved=False, warmup=True)

    max_diff = 0.0
    for row in sample:
        lgb_p = float(loaded.native_model.predict_proba(row.reshape(1, -1))[0])
        onnx_p = float(loaded.predict_raw(row.reshape(1, -1)))
        max_diff = max(max_diff, abs(lgb_p - onnx_p))

    return {
        "model_version": loaded.manifest.model_version,
        "onnx_artifact_path": loaded.manifest.onnx_artifact_path,
        "onnx_artifact_sha256": loaded.manifest.onnx_artifact_sha256,
        "max_abs_diff": max_diff,
        "parity_ok": max_diff < 1e-4,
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
