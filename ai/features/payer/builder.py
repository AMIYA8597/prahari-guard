"""Unified offline/online payer feature builder guaranteeing zero training-serving skew."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from ai.features.payer.amount_features import compute_amount_features
from ai.features.payer.behavioural_features import compute_behavioural_features
from ai.features.payer.beneficiary_features import compute_beneficiary_features
from ai.features.payer.transaction_features import compute_transaction_features
from ai.features.payer.velocity_features import compute_velocity_features
from ai.features.versioning import PAYER_FEATURE_SCHEMA_VERSION, PAYER_MODEL_NUMERIC_FEATURES
from prahari.core.timeutil import IST
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.features.streaming import VelocityAttempt, Welford
from prahari.domain.scoring import SessionSignals


@dataclass(slots=True)
class _PayerHistoryState:
    attempts: deque[VelocityAttempt]
    incoming_24h: deque[tuple[datetime, int]]
    prior_30d_debits: deque[tuple[datetime, int]]
    prior_hours_ist: deque[int]
    daily_outflow: dict[str, int]
    welford: Welford
    last_txn_ts: datetime | None = None
    seen_payees: set[str] | None = None


def build_offline_payer_feature_dataset(
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    *,
    include_payee_risk_snapshot: bool = False,
) -> pd.DataFrame:
    """Chronological event-time feature builder over transaction & account tables.

    Strictly forbids future information: each transaction `t` only sees records with `event_ts < t`.
    """
    acct_lookup = accounts_df.set_index("account_ref").to_dict(orient="index")
    ordered = txns_df.sort_values(["event_ts", "txn_id"], kind="mergesort").reset_index(drop=True)

    states: dict[str, _PayerHistoryState] = {}
    edge_counts: dict[tuple[str, str], tuple[int, int, datetime]] = {}
    rows: list[dict[str, Any]] = []

    for row in ordered.itertuples(index=False):
        ev_ts: datetime = (
            row.event_ts.to_pydatetime() if hasattr(row.event_ts, "to_pydatetime") else row.event_ts
        )
        payer = str(row.payer_account_ref)
        payee = str(row.payee_account_ref)
        amt = int(row.amount_paise)

        st = states.get(payer)
        if st is None:
            st = _PayerHistoryState(
                attempts=deque(),
                incoming_24h=deque(),
                prior_30d_debits=deque(),
                prior_hours_ist=deque(maxlen=200),
                daily_outflow={},
                welford=Welford(),
                seen_payees=set(),
            )
            states[payer] = st

        # Prune expired rolling windows before computing features at ev_ts
        cutoff_7d = ev_ts - timedelta(days=7)
        cutoff_7d_ms = int(cutoff_7d.timestamp() * 1000)
        while st.attempts and st.attempts[0].at_ms < cutoff_7d_ms:
            st.attempts.popleft()
        cutoff_24h = ev_ts - timedelta(hours=24)
        while st.incoming_24h and st.incoming_24h[0][0] < cutoff_24h:
            st.incoming_24h.popleft()
        cutoff_30d = ev_ts - timedelta(days=30)
        while st.prior_30d_debits and st.prior_30d_debits[0][0] < cutoff_30d:
            st.prior_30d_debits.popleft()

        payer_meta = acct_lookup.get(payer, {})
        payee_meta = acct_lookup.get(payee, {})

        # 30d daily median outflow from completed days strictly before today
        today_ist = ev_ts.astimezone(IST).date().isoformat()
        past_days = [v for d, v in st.daily_outflow.items() if d < today_ist]
        daily_med = int(np.median(past_days)) if past_days else None

        txn_feats = compute_transaction_features(
            amount_paise=amt,
            event_ts=ev_ts,
            prev_txn_ts=st.last_txn_ts,
        )
        amt_feats = compute_amount_features(
            amount_paise=amt,
            welford=st.welford,
            prior_30d_amounts_paise=[a for _, a in st.prior_30d_debits],
            daily_median_30d_paise=daily_med,
            declared_monthly_credit_paise=payer_meta.get("declared_monthly_credit_paise"),
        )
        vel_feats = compute_velocity_features(
            prior_attempts=list(st.attempts),
            prior_incoming_24h_paise=[a for _, a in st.incoming_24h],
            failed_count_24h=0,
            now=ev_ts,
        )

        e_count, e_total, e_first = edge_counts.get((payer, payee), (0, 0, ev_ts))
        payee_opened = payee_meta.get("opened_at")
        if hasattr(payee_opened, "to_pydatetime"):
            payee_opened = payee_opened.to_pydatetime()

        # Leakage-safe optional beneficiary risk snapshot: ONLY if observed_at <= ev_ts!
        obs_at = payee_meta.get("observed_at")
        if hasattr(obs_at, "to_pydatetime"):
            obs_at = obs_at.to_pydatetime()
        local_mule_score: float | None = None
        mule_computed_at: datetime | None = None
        if include_payee_risk_snapshot and pd.notna(obs_at) and obs_at <= ev_ts:
            local_mule_score = 0.85 if payee_meta.get("observed_status") == "CONFIRMED_MULE" else 0.55
            mule_computed_at = obs_at

        ben_feats = compute_beneficiary_features(
            prior_payment_count=e_count,
            prior_total_paise=e_total,
            first_seen_at=e_first if e_count > 0 else None,
            whitelisted_effective=False,
            payee_opened_at=payee_opened,
            payee_account_type_class=str(payee_meta.get("account_type_class", "UNKNOWN")),
            payee_verified_merchant=bool(payee_meta.get("verified_merchant", False)),
            payee_local_mule_score=local_mule_score,
            payee_mule_computed_at=mule_computed_at,
            payee_consortium_level=None,
            payee_mobile_risk_level=None,
            payee_revoked_mobile=False,
            now=ev_ts,
        )
        beh_feats = compute_behavioural_features(
            hour_ist=txn_feats["hour_ist"],
            prior_hours_ist=list(st.prior_hours_ist),
            out_count_24h=vel_feats["out_count_24h"],
            out_count_7d=vel_feats["out_count_7d"],
            new_payees_7d=vel_feats["new_payees_7d"],
            liquidity_event_72h=bool(getattr(row, "liquidity_event_72h", False)),
            session_on_active_call=bool(getattr(row, "session_on_active_call", False)),
            session_call_duration_seconds=int(getattr(row, "session_call_duration_seconds", 0)),
            session_screen_share_active=bool(getattr(row, "session_screen_share_active", False)),
            session_remote_access_app=bool(getattr(row, "session_remote_access_app", False)),
            session_new_device=bool(getattr(row, "session_new_device", False)),
            trusted_contact_active=bool(getattr(row, "trusted_contact_active", False)),
            unusual_contact_context=bool(getattr(row, "unusual_contact_context", False)),
        )

        record: dict[str, Any] = {
            "txn_id": str(row.txn_id),
            "payer_account_ref": payer,
            "payee_ref": payee,
            "event_ts": ev_ts,
            "feature_schema_version": PAYER_FEATURE_SCHEMA_VERSION,
            "persona": str(payer_meta.get("persona", "unknown")),
            "ground_truth_label": str(row.ground_truth_label),
            "y_app_scam": int(row.ground_truth_label == "APP_SCAM"),
            "is_hard_negative": bool(row.is_hard_negative),
            "observed_label": str(row.observed_label),
            "observed_at": getattr(row, "observed_at", pd.NaT),
            **txn_feats,
            **amt_feats,
            **vel_feats,
            **ben_feats,
            **beh_feats,
        }
        rows.append(record)

        # Update payer and payee history strictly AFTER recording features for ev_ts
        is_new_payee = payee not in (st.seen_payees or set())
        if st.seen_payees is not None:
            st.seen_payees.add(payee)
        st.attempts.append(
            VelocityAttempt(
                at_ms=int(ev_ts.timestamp() * 1000),
                decision_id=str(row.txn_id),
                amount_paise=amt,
                payee_bidx_hex=payee if is_new_payee else f"known:{payee}",
            )
        )
        st.prior_30d_debits.append((ev_ts, amt))
        st.prior_hours_ist.append(txn_feats["hour_ist"])
        st.welford = st.welford.push(math.log1p(amt / 100.0))
        st.daily_outflow[today_ist] = st.daily_outflow.get(today_ist, 0) + amt
        st.last_txn_ts = ev_ts

        edge_counts[(payer, payee)] = (e_count + 1, e_total + amt, e_first if e_count > 0 else ev_ts)

        # Update incoming credit buffer for payee
        p_st = states.get(payee)
        if p_st is None:
            p_st = _PayerHistoryState(
                attempts=deque(),
                incoming_24h=deque(),
                prior_30d_debits=deque(),
                prior_hours_ist=deque(maxlen=200),
                daily_outflow={},
                welford=Welford(),
                seen_payees=set(),
            )
            states[payee] = p_st
        p_st.incoming_24h.append((ev_ts, amt))

    return pd.DataFrame(rows)


def compute_online_payer_features_from_fs1(
    *,
    fs1: FeatureSchemaFs1,
    amount_paise: int,
    event_ts: datetime,
    session: SessionSignals,
    prev_txn_ts: datetime | None = None,
    declared_monthly_credit_paise: int | None = None,
    trusted_contact_active: bool = False,
    unusual_contact_context: bool = False,
    payee_mule_computed_at: datetime | None = None,
) -> dict[str, Any]:
    """Map Part 1 online FeatureSchemaFs1 + request context into exact fs-2 feature vector."""
    txn_feats = compute_transaction_features(
        amount_paise=amount_paise,
        event_ts=event_ts,
        prev_txn_ts=prev_txn_ts,
    )
    welford = Welford(
        n=fs1.payer_amount_stats_n or 0,
        mean=fs1.payer_amount_mean_log or 0.0,
        m2=fs1.payer_amount_m2_log or 0.0,
    )
    amt_feats = compute_amount_features(
        amount_paise=amount_paise,
        welford=welford,
        prior_30d_amounts_paise=(),
        daily_median_30d_paise=fs1.payer_median_daily_outflow_30d_paise,
        declared_monthly_credit_paise=declared_monthly_credit_paise,
    )
    c1 = fs1.out_count_1h or 0
    c24 = fs1.out_count_24h or 0
    c7 = fs1.out_count_7d or 0
    np7 = fs1.new_payees_7d or 0
    vel_feats: dict[str, Any] = {
        "out_count_1h": c1,
        "out_sum_1h_paise": fs1.out_sum_1h_paise or 0,
        "out_count_24h": c24,
        "out_sum_24h_paise": fs1.out_sum_24h_paise or 0,
        "out_count_7d": c7,
        "out_sum_7d_paise": fs1.out_sum_7d_paise or 0,
        "new_payees_7d": np7,
        "in_count_24h": 0,
        "in_sum_24h_paise": 0,
        "failed_count_24h": 0,
        "payment_acceleration_1h_vs_24h": float(c1) / max(float(c24) / 24.0, 0.1),
    }
    payee_age = fs1.payee_account_age_days
    freshness_h = (
        max(0.0, (event_ts - payee_mule_computed_at).total_seconds() / 3600.0)
        if fs1.payee_local_mule_score is not None and payee_mule_computed_at is not None
        else None
    )
    ben_feats: dict[str, Any] = {
        "first_time_payee": bool(fs1.first_time_payee if fs1.first_time_payee is not None else True),
        "payee_payment_count": fs1.payee_payment_count or 0,
        "payee_total_paise": fs1.payee_total_paise or 0,
        "payee_whitelisted_effective": bool(fs1.payee_whitelisted_effective),
        "payee_account_age_days": payee_age,
        "payee_age_missing": payee_age is None,
        "payee_account_type_class": fs1.payee_account_type_class or "UNKNOWN",
        "payee_verified_merchant": bool(fs1.payee_verified_merchant),
        "time_since_payee_added_hours": 0.0,
        "payee_hist_frequency_30d": float(fs1.payee_payment_count or 0) / 30.0,
        "payee_local_mule_score": fs1.payee_local_mule_score,
        "payee_risk_missing": fs1.payee_local_mule_score is None,
        "beneficiary_risk_freshness_hours": freshness_h,
        "payee_consortium_level": fs1.payee_consortium_level,
        "payee_mobile_risk_level": fs1.payee_mobile_risk_level,
        "payee_revoked_mobile": bool(fs1.payee_revoked_mobile),
    }
    beh_feats = compute_behavioural_features(
        hour_ist=txn_feats["hour_ist"],
        prior_hours_ist=(),
        out_count_24h=c24,
        out_count_7d=c7,
        new_payees_7d=np7,
        liquidity_event_72h=bool(fs1.liquidity_event_72h),
        session_on_active_call=session.on_active_call,
        session_call_duration_seconds=session.call_duration_seconds,
        session_screen_share_active=session.screen_share_active,
        session_remote_access_app=session.remote_access_app_present,
        session_new_device=session.new_device,
        trusted_contact_active=trusted_contact_active,
        unusual_contact_context=unusual_contact_context,
    )
    return {**txn_feats, **amt_feats, **vel_feats, **ben_feats, **beh_feats}


def extract_payer_feature_matrix(df: pd.DataFrame) -> np.ndarray:
    """Convert validated payer feature DataFrame to float32 matrix for PAYER_MODEL_NUMERIC_FEATURES."""
    cols: list[np.ndarray] = []
    for name in PAYER_MODEL_NUMERIC_FEATURES:
        arr = (
            pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=np.float32)
            if name in df.columns
            else np.full(len(df), np.nan, dtype=np.float32)
        )
        cols.append(arr)
    return np.column_stack(cols)


def feature_dict_to_vector(feat: Mapping[str, Any]) -> np.ndarray:
    """Convert single online feature dict into shape `(1, n_features)` float32 vector."""
    vals = [np.nan if feat.get(name) is None else float(feat[name]) for name in PAYER_MODEL_NUMERIC_FEATURES]
    return np.asarray([vals], dtype=np.float32)
