"""Inference stage latency measurement and sub-100ms budget checker."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

MAX_LATENCY_SAMPLES = 10_000


@dataclass(slots=True)
class InferenceLatencyTracker:
    """Tracks per-stage inference durations against configurable budget targets."""

    budget_total_ms: float = 100.0
    budget_inference_ms: float = 10.0
    # Bounded: the provider lives for the whole process, so an unbounded list would grow forever
    # and percentiles would describe all history instead of recent traffic.
    samples_ms: deque[float] = field(default_factory=lambda: deque(maxlen=MAX_LATENCY_SAMPLES))
    fallback_count: int = 0
    total_count: int = 0

    def record(self, duration_ms: float, *, used_fallback: bool = False) -> None:
        self.total_count += 1
        if used_fallback:
            self.fallback_count += 1
        self.samples_ms.append(float(duration_ms))

    def summary(self) -> dict[str, float]:
        if not self.samples_ms:
            return {
                "count": 0.0,
                "p50_ms": 0.0,
                "p95_ms": 0.0,
                "p99_ms": 0.0,
                "max_ms": 0.0,
                "fallback_rate": 0.0,
            }
        arr = np.asarray(self.samples_ms, dtype=float)
        return {
            "count": float(len(arr)),
            "p50_ms": float(np.percentile(arr, 50)),
            "p95_ms": float(np.percentile(arr, 95)),
            "p99_ms": float(np.percentile(arr, 99)),
            "max_ms": float(np.max(arr)),
            "fallback_rate": float(self.fallback_count) / float(max(self.total_count, 1)),
            "meets_10ms_inference_p95": float(np.percentile(arr, 95) <= self.budget_inference_ms),
        }
