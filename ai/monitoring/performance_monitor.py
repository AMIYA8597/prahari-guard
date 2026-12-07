"""Runtime latency and fallback-rate monitoring against budget SLAs."""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ai.monitoring.data_drift import DriftSeverity


class LatencyHealthReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_count: int = Field(ge=0)
    p50_ms: float = Field(ge=0.0)
    p95_ms: float = Field(ge=0.0)
    p99_ms: float = Field(ge=0.0)
    max_ms: float = Field(ge=0.0)
    fallback_rate: float = Field(ge=0.0, le=1.0)
    budget_p95_ms: float = Field(gt=0.0)
    severity: DriftSeverity


def evaluate_latency_health(
    durations_ms: list[float] | np.ndarray,
    *,
    fallback_rate: float = 0.0,
    budget_p95_ms: float = 100.0,
) -> LatencyHealthReport:
    """Assess real-time inference latency quantiles and fallback usage against SLA."""
    arr = np.asarray(durations_ms, dtype=float)
    arr = arr[np.isfinite(arr) & (arr >= 0.0)]
    if len(arr) == 0:
        return LatencyHealthReport(
            sample_count=0,
            p50_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            max_ms=0.0,
            fallback_rate=float(fallback_rate),
            budget_p95_ms=float(budget_p95_ms),
            severity="NORMAL",
        )

    p50 = float(np.percentile(arr, 50))
    p95 = float(np.percentile(arr, 95))
    p99 = float(np.percentile(arr, 99))
    mx = float(np.max(arr))

    severity: DriftSeverity = "NORMAL"
    if p95 > budget_p95_ms or fallback_rate >= 0.25:
        severity = "CRITICAL"
    elif p95 > 0.8 * budget_p95_ms or fallback_rate >= 0.10:
        severity = "DEGRADED"
    elif p99 > budget_p95_ms or fallback_rate >= 0.03:
        severity = "WATCH"

    return LatencyHealthReport(
        sample_count=len(arr),
        p50_ms=round(p50, 4),
        p95_ms=round(p95, 4),
        p99_ms=round(p99, 4),
        max_ms=round(mx, 4),
        fallback_rate=round(float(fallback_rate), 6),
        budget_p95_ms=float(budget_p95_ms),
        severity=severity,
    )
