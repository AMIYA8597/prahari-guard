"""YAML configuration loader for ai/config/*.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ai.reproducibility import AI_ROOT


def load_ai_config(name: str) -> dict[str, Any]:
    """Load a YAML config from ai/config/<name>.yaml."""
    filename = name if name.endswith(".yaml") else f"{name}.yaml"
    path = AI_ROOT / "config" / filename
    if not path.exists():
        msg = f"AI config file not found: {path}"
        raise FileNotFoundError(msg)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        msg = f"AI config {path} must be a YAML mapping"
        raise TypeError(msg)
    return data


def ensure_ai_directories() -> dict[str, Path]:
    """Ensure required data and artifact subdirectories exist."""
    dirs = {
        "raw": AI_ROOT / "data" / "raw",
        "interim": AI_ROOT / "data" / "interim",
        "processed": AI_ROOT / "data" / "processed",
        "external": AI_ROOT / "data" / "external",
        "synthetic": AI_ROOT / "data" / "synthetic",
        "data_manifests": AI_ROOT / "data" / "manifests",
        "models": AI_ROOT / "artifacts" / "models",
        "calibrators": AI_ROOT / "artifacts" / "calibrators",
        "encoders": AI_ROOT / "artifacts" / "encoders",
        "reports": AI_ROOT / "artifacts" / "reports",
        "model_manifests": AI_ROOT / "artifacts" / "manifests",
    }
    for p in dirs.values():
        p.mkdir(parents=True, exist_ok=True)
    return dirs
