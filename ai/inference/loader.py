"""Checksum-verified artifact loader with ONNX Runtime CPU warm-up and calibrator matching."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

import numpy as np
import onnxruntime as ort

from ai.calibration.calibrator import ProbabilityCalibrator
from ai.explainability.payer_shap import PayerShapExplainer
from ai.features.versioning import PAYER_FEATURE_SCHEMA_VERSION, PAYER_MODEL_NUMERIC_FEATURES
from ai.inference.validation import validate_schema_compatibility
from ai.models.mule.model import MuleXGBoostModel
from ai.models.payer.model import PayerLightGBMModel
from ai.reproducibility import AI_ROOT, sha256_bytes
from ai.schemas.model_schema import ModelManifest


def _pure_path(path_str: str) -> PurePath:
    # Manifests written on Windows hold backslash paths; parse them as Windows paths on every
    # OS (on POSIX, PurePosixPath would treat the whole string as one file name).
    if "\\" in path_str or (len(path_str) > 1 and path_str[1] == ":"):
        return PureWindowsPath(path_str)
    return PurePosixPath(path_str)


def _resolve_portable_artifact(path_str: str, default_subdir: str) -> Path:
    """Resolve a stored artifact path portably.

    Order: a path relative to ``AI_ROOT`` (what manifests store now); an existing absolute
    path; otherwise ``AI_ROOT/artifacts/<default_subdir>/<file name>`` (legacy absolute paths
    from another machine). Relative paths may not escape ``AI_ROOT``. The caller verifies the
    sha256 of whatever is returned, so a wrong file can never be loaded silently.
    """
    root = AI_ROOT.resolve()
    pure = _pure_path(path_str)
    if not pure.is_absolute() and not pure.drive:
        candidate = root.joinpath(*pure.parts).resolve()
        if candidate.is_relative_to(root) and candidate.exists():
            return candidate
    else:
        direct = Path(path_str)
        if direct.exists():
            return direct
    return (root / "artifacts" / default_subdir / pure.name).resolve()


@dataclass(slots=True)
class LoadedPayerArtifact:
    manifest: ModelManifest
    native_model: PayerLightGBMModel
    onnx_session: ort.InferenceSession | None
    onnx_input_name: str | None
    calibrator: ProbabilityCalibrator | None
    explainer: PayerShapExplainer | None

    def predict_raw(self, x_mat: np.ndarray) -> float:
        arr = np.asarray(x_mat, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if self.onnx_session is not None and self.onnx_input_name is not None:
            outs = self.onnx_session.run(None, {self.onnx_input_name: arr})
            return float(np.asarray(outs[1], dtype=float)[0, 1])
        return float(self.native_model.predict_proba(arr)[0])


@dataclass(slots=True)
class LoadedMuleArtifact:
    manifest: ModelManifest
    model: MuleXGBoostModel
    calibrator: ProbabilityCalibrator | None


def load_payer_artifact(
    manifest_path: str | Path,
    *,
    expected_schema_version: str = PAYER_FEATURE_SCHEMA_VERSION,
    prefer_onnx: bool = True,
    require_approved: bool = False,
    warmup: bool = True,
) -> LoadedPayerArtifact:
    """Load, checksum-verify, schema-validate, and warm up a Payer model artifact."""
    m_path = Path(manifest_path)
    if not m_path.exists():
        msg = f"Payer manifest not found: {m_path}"
        raise FileNotFoundError(msg)

    manifest = ModelManifest.model_validate_json(m_path.read_text(encoding="utf-8"))
    validate_schema_compatibility(manifest, expected_schema_version)

    if require_approved and manifest.approval_state not in ("APPROVED", "DEPLOYED"):
        msg = f"Model {manifest.model_version} has unapproved state {manifest.approval_state!r}"
        raise PermissionError(msg)

    native_model = PayerLightGBMModel.load(
        _resolve_portable_artifact(manifest.artifact_path, "models"),
        expected_sha256=manifest.artifact_sha256,
    )

    calibrator: ProbabilityCalibrator | None = None
    if manifest.calibration and manifest.calibration.calibrator_artifact_path:
        calibrator = ProbabilityCalibrator.load(
            _resolve_portable_artifact(manifest.calibration.calibrator_artifact_path, "calibrators"),
            expected_sha256=manifest.calibration.calibrator_sha256,
        )
        if calibrator.model_version != manifest.model_version:
            msg = f"Calibrator/model mismatch: {calibrator.model_version} != {manifest.model_version}"
            raise ValueError(msg)

    onnx_sess: ort.InferenceSession | None = None
    onnx_inp: str | None = None
    if prefer_onnx and manifest.onnx_artifact_path:
        op = _resolve_portable_artifact(manifest.onnx_artifact_path, "models")
        if not op.exists():
            msg = f"ONNX artifact missing: {op}"
            raise FileNotFoundError(msg)
        # The ONNX graph is what actually scores live payments, so its checksum is mandatory and
        # the session is built from the exact bytes that were hashed.
        if not manifest.onnx_artifact_sha256:
            msg = f"ONNX artifact {op} has no onnx_artifact_sha256 in its manifest"
            raise ValueError(msg)
        onnx_bytes = op.read_bytes()
        if sha256_bytes(onnx_bytes) != manifest.onnx_artifact_sha256:
            msg = f"ONNX artifact checksum mismatch for {op}"
            raise ValueError(msg)
        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 1
        sess_opts.inter_op_num_threads = 1
        onnx_sess = ort.InferenceSession(
            onnx_bytes, sess_options=sess_opts, providers=["CPUExecutionProvider"]
        )
        onnx_inp = onnx_sess.get_inputs()[0].name

    explainer = PayerShapExplainer(native_model.booster, PAYER_MODEL_NUMERIC_FEATURES)

    loaded = LoadedPayerArtifact(
        manifest=manifest,
        native_model=native_model,
        onnx_session=onnx_sess,
        onnx_input_name=onnx_inp,
        calibrator=calibrator,
        explainer=explainer,
    )
    if warmup:
        dummy = np.zeros((1, len(PAYER_MODEL_NUMERIC_FEATURES)), dtype=np.float32)
        _ = loaded.predict_raw(dummy)
    return loaded


def load_mule_artifact(
    manifest_path: str | Path,
    *,
    require_approved: bool = False,
) -> LoadedMuleArtifact:
    """Load and checksum-verify a Mule XGBoost artifact and matching calibrator."""
    m_path = Path(manifest_path)
    if not m_path.exists():
        msg = f"Mule manifest not found: {m_path}"
        raise FileNotFoundError(msg)
    manifest = ModelManifest.model_validate_json(m_path.read_text(encoding="utf-8"))
    if require_approved and manifest.approval_state not in ("APPROVED", "DEPLOYED"):
        msg = f"Mule model {manifest.model_version} is not approved ({manifest.approval_state})"
        raise PermissionError(msg)

    model = MuleXGBoostModel.load(
        _resolve_portable_artifact(manifest.artifact_path, "models"),
        expected_sha256=manifest.artifact_sha256,
    )
    calibrator: ProbabilityCalibrator | None = None
    if manifest.calibration and manifest.calibration.calibrator_artifact_path:
        calibrator = ProbabilityCalibrator.load(
            _resolve_portable_artifact(manifest.calibration.calibrator_artifact_path, "calibrators"),
            expected_sha256=manifest.calibration.calibrator_sha256,
        )
    return LoadedMuleArtifact(manifest=manifest, model=model, calibrator=calibrator)
