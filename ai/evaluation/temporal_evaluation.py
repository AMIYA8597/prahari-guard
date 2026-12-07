"""Leakage-safe chronological train/validation/calibration/test splitting."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(slots=True)
class TemporalSplits:
    train: pd.DataFrame
    val: pd.DataFrame
    cal: pd.DataFrame
    test: pd.DataFrame
    train_period: str
    val_period: str
    cal_period: str
    test_period: str


def temporal_train_val_cal_test_split(
    df: pd.DataFrame,
    *,
    ts_col: str = "event_ts",
    train_frac: float = 0.60,
    val_frac: float = 0.15,
    cal_frac: float = 0.10,
) -> TemporalSplits:
    """Split DataFrame strictly chronologically without shuffling across time."""
    ordered = df.sort_values(ts_col, kind="mergesort").reset_index(drop=True)
    n = len(ordered)
    i1 = int(n * train_frac)
    i2 = int(n * (train_frac + val_frac))
    i3 = int(n * (train_frac + val_frac + cal_frac))

    train = ordered.iloc[:i1].copy()
    val = ordered.iloc[i1:i2].copy()
    cal = ordered.iloc[i2:i3].copy()
    test = ordered.iloc[i3:].copy()

    def _period(frame: pd.DataFrame) -> str:
        if frame.empty:
            return "empty"
        return f"{frame[ts_col].iloc[0].isoformat()}..{frame[ts_col].iloc[-1].isoformat()}"

    return TemporalSplits(
        train=train,
        val=val,
        cal=cal,
        test=test,
        train_period=_period(train),
        val_period=_period(val),
        cal_period=_period(cal),
        test_period=_period(test),
    )
