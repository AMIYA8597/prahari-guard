"""Reproducibility, deterministic seeding, checksums, logging, and local MLflow helpers."""

from __future__ import annotations

import hashlib
import os
import random
from pathlib import Path
from typing import Any

import numpy as np
import structlog

AI_ROOT = Path(__file__).resolve().parent
REPO_ROOT = AI_ROOT.parent
DEFAULT_MLRUNS_URI = (REPO_ROOT / "mlruns").as_uri()


def portable_artifact_ref(path: str | Path) -> str:
    """Return a machine-independent reference for an artifact path stored in manifests/reports.

    Paths inside ``ai/`` become POSIX paths relative to ``AI_ROOT`` (e.g.
    ``artifacts/models/payer-lgbm-v1.onnx``), so tracked manifests never leak a developer's
    directory layout and resolve identically on Windows, Linux CI and in containers.
    Paths outside ``ai/`` (e.g. a scratch training directory) stay absolute, since a bare
    file name could not be resolved again.
    """
    p = Path(path).resolve()
    root = AI_ROOT.resolve()
    if p.is_relative_to(root):
        return p.relative_to(root).as_posix()
    return str(p)


def _require_mlflow() -> Any:
    """Lazy-import optional MLflow tracking dependency so inference stays decoupled."""
    try:
        import mlflow
    except ImportError as exc:
        msg = "MLflow tracking requires optional extra: pip install 'prahari-ai[tracking]'"
        raise RuntimeError(msg) from exc
    return mlflow


def set_global_seed(seed: int = 42) -> int:
    """Seed Python stdlib, NumPy, and PyTorch (if available) deterministically.

    ``PYTHONHASHSEED`` only affects interpreters started *after* it is set (worker
    subprocesses); it cannot change string hashing in the running process. In-process
    determinism therefore never relies on set/dict iteration order of string keys: every
    pipeline sorts before it iterates (see ``tests/unit/test_training_integrity.py``).
    """
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)
    try:
        import torch

        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        # warn_only: a PyG op without a deterministic kernel warns instead of aborting training.
        torch.use_deterministic_algorithms(True, warn_only=True)
    except ImportError:
        pass
    return seed


def sha256_file(path: str | Path) -> str:
    """Compute SHA-256 hex digest of a file using streaming reads."""
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def get_git_commit_sha() -> str:
    """Return current HEAD commit SHA without invoking external subprocesses."""
    head_file = REPO_ROOT / ".git" / "HEAD"
    try:
        head_text = head_file.read_text(encoding="utf-8").strip()
        if head_text.startswith("ref: "):
            ref_path = (REPO_ROOT / ".git" / head_text[5:].strip()).resolve()
            if ref_path.is_relative_to(REPO_ROOT / ".git") and ref_path.exists():
                return ref_path.read_text(encoding="utf-8").strip()[:7] or "unknown"
            return "unknown"
        return head_text[:7] or "unknown"
    except Exception:
        return "unknown"


def configure_mlflow(experiment_name: str, tracking_uri: str | None = None) -> str:
    """Configure local file-backed MLflow tracking URI and experiment."""
    uri = tracking_uri or DEFAULT_MLRUNS_URI
    if uri.startswith("file:"):
        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow = _require_mlflow()
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment(experiment_name)
    return uri


def log_mlflow_experiment(
    *,
    experiment_name: str,
    run_name: str,
    params: dict[str, Any],
    metrics: dict[str, float],
    tags: dict[str, str] | None = None,
    artifact_paths: list[str | Path] | None = None,
    tracking_uri: str | None = None,
) -> str:
    """Log reproducible parameters, metrics, tags, and artifacts to local MLflow."""
    mlflow = _require_mlflow()
    configure_mlflow(experiment_name, tracking_uri=tracking_uri)
    with mlflow.start_run(run_name=run_name) as run:
        flat_params = {k: str(v)[:500] for k, v in params.items()}
        if flat_params:
            mlflow.log_params(flat_params)
        clean_metrics = {k: float(v) for k, v in metrics.items() if np.isfinite(float(v))}
        if clean_metrics:
            mlflow.log_metrics(clean_metrics)
        if tags:
            mlflow.set_tags(tags)
        for ap in artifact_paths or []:
            p = Path(ap)
            if p.is_file():
                mlflow.log_artifact(str(p))
            elif p.is_dir():
                mlflow.log_artifacts(str(p))
        return str(run.info.run_id)


def get_ai_logger(name: str = "prahari.ai") -> structlog.BoundLogger:
    """Return a logger that uses whatever structlog configuration the host process installed.

    Library code must never call ``structlog.configure``: the backend imports this package at
    runtime, and reconfiguring would drop its mandatory PII-redaction processor (R13).
    """
    return structlog.get_logger(name)  # type: ignore[no-any-return]
