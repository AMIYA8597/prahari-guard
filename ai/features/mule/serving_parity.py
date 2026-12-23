"""Point-in-time ``MuleFeatureVector`` with the exact semantics of the backend feature store.

Mirrors ``prahari.adapters.features.memory.InMemoryFeatureStore.compute_mule_features`` (and the
Postgres/Redis stores, which share the definitions) over an AI account ledger, re-using the
backend's own pure streaming helpers (``InflowQueue``, ``update_dwell``, ``weighted_median``).
Parity is asserted against the backend in-memory store by ``tests/unit/test_serving_parity.py``.

Ledger mapping (one row per side of a ScamWorld transaction, see ``features.mule.builder``):

* ``direction`` CREDIT/DEBIT, ``amount_paise``, ``event_ts`` -> ``occurred_at``.
* ``counterparty_ref`` -> distinct-payer identity; ``counterparty_institution`` -> bank code.
* ``device_changed_before``: the account's *own* session showed a new device, i.e.
  ``session_new_device`` on the account's DEBIT rows (a payer's device says nothing about the payee).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

import pandas as pd

from prahari.domain.features.schema import MuleFeatureVector
from prahari.domain.features.streaming import DwellTxn, InflowQueue, update_dwell, weighted_median

_DORMANCY_MIN_AGE_DAYS = 90


@dataclass(frozen=True, slots=True)
class LedgerTxn:
    occurred_at: datetime
    direction: Literal["CREDIT", "DEBIT"]
    amount_paise: int
    counterparty: str | None
    counterparty_bank: str | None
    device_changed_before: bool


def ledger_rows_to_txns(acct_txns: pd.DataFrame) -> list[LedgerTxn]:
    """Convert one account's ledger rows into time-ordered ``LedgerTxn`` (stable on ties)."""
    if acct_txns.empty:
        return []
    order = ["event_ts", "txn_id"] if "txn_id" in acct_txns.columns else ["event_ts"]
    ordered = acct_txns.sort_values(order, kind="mergesort")
    out: list[LedgerTxn] = []
    for r in ordered.itertuples(index=False):
        ts = r.event_ts.to_pydatetime() if hasattr(r.event_ts, "to_pydatetime") else r.event_ts
        direction: Literal["CREDIT", "DEBIT"] = "CREDIT" if r.direction == "CREDIT" else "DEBIT"
        out.append(
            LedgerTxn(
                occurred_at=ts,
                direction=direction,
                amount_paise=int(r.amount_paise),
                counterparty=str(r.counterparty_ref) if pd.notna(r.counterparty_ref) else None,
                counterparty_bank=(
                    str(r.counterparty_institution) if pd.notna(r.counterparty_institution) else None
                ),
                device_changed_before=bool(direction == "DEBIT" and bool(r.session_new_device)),
            )
        )
    return out


def compute_serving_mule_vector(
    txns: Sequence[LedgerTxn],
    *,
    opened_at: datetime | None,
    expected_monthly_credit_paise: int | None,
    now: datetime,
) -> MuleFeatureVector:
    """Same arithmetic, windows and boundaries as the backend ``compute_mule_features``."""
    age_days = max((now - opened_at).days, 0) if opened_at is not None else 0
    visible = [t for t in txns if t.occurred_at <= now]  # caller passes time-ordered txns
    cutoff_24h = now - timedelta(hours=24)
    cutoff_72h = now - timedelta(hours=72)
    cutoff_30d = now - timedelta(days=30)
    cutoff_90d = now - timedelta(days=90)

    credits_24h = [t for t in visible if t.direction == "CREDIT" and t.occurred_at >= cutoff_24h]
    credits_24h_paise = sum(t.amount_paise for t in credits_24h)
    distinct_payers = {t.counterparty for t in credits_24h if t.counterparty is not None}
    distinct_banks = {t.counterparty_bank for t in credits_24h if t.counterparty_bank}

    credits_30d_paise = sum(
        t.amount_paise for t in visible if t.direction == "CREDIT" and t.occurred_at >= cutoff_30d
    )
    declared_ratio: float | None = None
    if expected_monthly_credit_paise is not None and expected_monthly_credit_paise > 0:
        declared_ratio = credits_30d_paise / float(expected_monthly_credit_paise)

    queue = InflowQueue()
    fast_out_24h = 0
    for t in visible:
        if t.occurred_at < cutoff_72h:
            continue
        upd = update_dwell(
            queue, DwellTxn(direction=t.direction, at=t.occurred_at, amount_paise=t.amount_paise)
        )
        if t.occurred_at >= cutoff_24h:
            fast_out_24h += upd.fast_out_paise

    had_prior_activity = any(cutoff_90d <= t.occurred_at < cutoff_24h for t in visible)
    return MuleFeatureVector(
        account_age_days=age_days,
        credits_24h_count=len(credits_24h),
        credits_24h_paise=credits_24h_paise,
        distinct_payers_24h=len(distinct_payers),
        distinct_payer_banks_24h=len(distinct_banks),
        pass_through_ratio_1h=(fast_out_24h / float(credits_24h_paise) if credits_24h_paise > 0 else None),
        median_dwell_minutes=weighted_median(list(queue.samples)),
        credits_30d_paise=credits_30d_paise,
        declared_ratio_30d=declared_ratio,
        dormant_reactivated=(
            age_days >= _DORMANCY_MIN_AGE_DAYS and len(credits_24h) > 0 and not had_prior_activity
        ),
        new_device_before_burst=len(credits_24h) > 0
        and any(t.device_changed_before and t.occurred_at >= cutoff_72h for t in visible),
    )


SERVING_MULE_FIELDS: tuple[str, ...] = (
    "account_age_days",
    "credits_24h_count",
    "credits_24h_paise",
    "distinct_payers_24h",
    "distinct_payer_banks_24h",
    "pass_through_ratio_1h",
    "median_dwell_minutes",
    "declared_ratio_30d",
    "dormant_reactivated",
    "new_device_before_burst",
)
"""Model columns whose definition is *owned by the backend* ``MuleFeatureVector``.

``credits_30d_paise`` is exposed to the model as ``incoming_amount_30d_paise``. Every other
column in ``MULE_MODEL_TABULAR_FEATURES`` is an AI-only analytic feature, documented in
``docs/MULE_MODEL_DESIGN.md`` (they are not served online because the hybrid model is offline).
"""
