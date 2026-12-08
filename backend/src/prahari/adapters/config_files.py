"""Config file location and SOP config loading (I/O kept out of `domain/`).

Config files resolve from exactly one root: `PRAHARI_CONFIG_DIR` when set (the container
image sets `/app/config`), otherwise `backend/config` in a source checkout. The working
directory is never probed, so the loaded SOP/notice/model set cannot change with cwd.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

from prahari.domain.sop_config import SopConfig

CONFIG_DIR_ENV = "PRAHARI_CONFIG_DIR"
_SOURCE_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
_DEFAULT_SOP_FILE = "sop/rbi_draft_2026_09_11.yaml"


def config_dir() -> Path:
    """Return the config root: `PRAHARI_CONFIG_DIR` if set, else `backend/config`."""
    override = os.environ.get(CONFIG_DIR_ENV, "").strip()
    return Path(override) if override else _SOURCE_CONFIG_DIR


def resolve_config_path(rel_or_abs: str | Path) -> Path:
    """Resolve an absolute path as-is, or a `config/...`-style relative path under `config_dir()`."""
    candidate = Path(rel_or_abs)
    if candidate.is_absolute():
        return candidate
    parts = candidate.parts
    if parts and parts[0] == "config":
        candidate = Path(*parts[1:])
    return config_dir() / candidate


def load_sop_config(path: Path | None = None) -> SopConfig:
    """Load and validate an SOP configuration YAML file."""
    target = path or resolve_config_path(_DEFAULT_SOP_FILE)
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    return SopConfig.model_validate(raw)


@lru_cache(maxsize=4)
def default_sop_config() -> SopConfig:
    """Return the cached default SOP configuration (`<config_dir>/sop/rbi_draft_2026_09_11.yaml`)."""
    return load_sop_config()
