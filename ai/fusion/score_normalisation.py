"""Score normalization and staleness adjustments prior to fusion."""

from __future__ import annotations

import numpy as np


def clip_probability(score: float) -> float:
    """Ensure probability score lies cleanly in [0.0, 1.0]."""
    if not np.isfinite(score):
        msg = f"Non-finite risk score: {score!r}"
        raise ValueError(msg)
    return float(np.clip(score, 0.0, 1.0))


def adjust_for_staleness(score: float, *, is_stale: bool, stale_penalty: float = 0.05) -> float:
    """Apply conservative uncertainty nudge toward 0.5 when a snapshot is stale."""
    p = clip_probability(score)
    if not is_stale:
        return p
    return float(np.clip(p + (0.5 - p) * stale_penalty, 0.0, 1.0))
