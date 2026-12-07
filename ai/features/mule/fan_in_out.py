"""Fan-in, fan-out, HHI concentration, and institution diversity features."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd


def _hhi(amounts: pd.Series) -> float:
    total = float(amounts.sum())
    if total <= 0.0:
        return 0.0
    shares = amounts.to_numpy(dtype=np.float64) / total
    return float(np.sum(shares * shares))


def compute_fan_in_out_features(
    *,
    acct_txns: pd.DataFrame,
    cutoff_ts: datetime,
) -> dict[str, Any]:
    """Compute 24h fan-in/fan-out and 30d counterparty concentration metrics."""
    c24 = cutoff_ts - timedelta(hours=24)
    c30 = cutoff_ts - timedelta(days=30)
    tx24 = acct_txns[acct_txns["event_ts"] >= c24]
    tx30 = acct_txns[acct_txns["event_ts"] >= c30]

    cr24 = tx24[tx24["direction"] == "CREDIT"]
    db24 = tx24[tx24["direction"] == "DEBIT"]
    cr30 = tx30[tx30["direction"] == "CREDIT"]
    db30 = tx30[tx30["direction"] == "DEBIT"]

    in_by_sender = (
        cr30.groupby("counterparty_ref")["amount_paise"].sum() if not cr30.empty else pd.Series(dtype=float)
    )
    out_by_recv = (
        db30.groupby("counterparty_ref")["amount_paise"].sum() if not db30.empty else pd.Series(dtype=float)
    )

    return {
        "credits_24h_count": len(cr24),
        "credits_24h_paise": int(cr24["amount_paise"].sum()),
        "debits_24h_count": len(db24),
        "debits_24h_paise": int(db24["amount_paise"].sum()),
        "distinct_payers_24h": int(cr24["counterparty_ref"].nunique()),
        "distinct_payer_banks_24h": int(cr24["counterparty_institution"].nunique()),
        "distinct_payees_24h": int(db24["counterparty_ref"].nunique()),
        "incoming_hhi_concentration": _hhi(in_by_sender),
        "outgoing_hhi_concentration": _hhi(out_by_recv),
        "counterparty_institution_diversity": int(tx30["counterparty_institution"].nunique()),
    }
