"""Load and validate YAML model & policy baseline configs from backend/config/."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from prahari.domain.policy import CompiledPolicy, compile_policy
from prahari.domain.scoring import BaselineMuleModel, BaselinePayerModel

_BACKEND_ROOT = Path(__file__).resolve().parents[3]


def resolve_config_path(rel_or_abs: str) -> Path:
    """Resolve config file relative to backend/ if not already absolute."""
    candidate = Path(rel_or_abs)
    if candidate.is_absolute():
        return candidate
    if candidate.exists():
        return candidate
    return _BACKEND_ROOT / candidate


def load_yaml_mapping(path_str: str) -> dict[str, Any]:
    """Load YAML file ensuring top-level mapping."""
    resolved = resolve_config_path(path_str)
    data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        msg = f"Config {resolved} must contain a top-level YAML mapping"
        raise TypeError(msg)
    return data


def load_baseline_payer_model(
    path_str: str = "config/models/baseline_payer_v1.yaml",
) -> BaselinePayerModel:
    """Load baseline payer heuristic model from YAML."""
    return BaselinePayerModel(load_yaml_mapping(path_str))


def load_baseline_mule_model(
    path_str: str = "config/models/baseline_mule_v1.yaml",
) -> BaselineMuleModel:
    """Load baseline mule heuristic model from YAML."""
    return BaselineMuleModel(load_yaml_mapping(path_str))


def load_default_compiled_policy(
    path_str: str = "config/policy/default_v1.yaml",
) -> tuple[dict[str, Any], CompiledPolicy]:
    """Load and compile default policy YAML."""
    raw = load_yaml_mapping(path_str)
    return raw, compile_policy(raw)
