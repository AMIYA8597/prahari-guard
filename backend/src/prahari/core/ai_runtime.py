"""Locate the optional Layer 2 ``ai`` package in a repo checkout or a container image."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# backend/src/prahari/core/ai_runtime.py -> repo root in a source checkout.
_CHECKOUT_ROOT = Path(__file__).resolve().parents[4]


def locate_ai_package() -> Path | None:
    """Return the directory of the importable ``ai`` package, or None when it is absent.

    In a source checkout the repo root is put on ``sys.path``; in the AI-enabled container
    image ``ai`` is importable via ``PYTHONPATH`` and the checkout heuristic does not apply
    (installed code lives under site-packages). An unrelated top-level ``ai`` module is
    ignored: the package must contain ``inference/``.
    """
    if (_CHECKOUT_ROOT / "ai" / "inference").is_dir() and str(_CHECKOUT_ROOT) not in sys.path:
        sys.path.insert(0, str(_CHECKOUT_ROOT))
    spec = importlib.util.find_spec("ai")
    if spec is None or spec.origin is None:
        return None
    root = Path(spec.origin).resolve().parent
    return root if (root / "inference").is_dir() else None
