"""Account-level mule feature dataset builder aligned with Part 1 MuleFeatureVector."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from ai.features.mule.account_features import compute_account_level_features
from ai.features.mule.counterparty_features import compute_counterparty_relationship_features
from ai.features.mule.fan_in_out import compute_fan_in_out_features
from ai.features.mule.pass_through import compute_pass_through_features
from ai.features.mule.serving_parity import (
    SERVING_MULE_FIELDS,
    compute_serving_mule_vector,
    ledger_rows_to_txns,
)
from ai.features.mule.temporal_features import compute_temporal_mule_features
from ai.features.versioning import MULE_FEATURE_SCHEMA_VERSION
from prahari.domain.features.schema import MuleFeatureVector


def _prepare_account_ledger(txns_df: pd.DataFrame, cutoff_ts: datetime) -> pd.DataFrame:
    ts_c = pd.Timestamp(cutoff_ts)
    cutoff = pd.Timestamp(cutoff_ts, tz="UTC") if ts_c.tz is None else ts_c
    eligible = txns_df[txns_df["event_ts"] <= cutoff]
    if eligible.empty:
        return pd.DataFrame(
            columns=[
                "txn_id",
                "account_ref",
                "counterparty_ref",
                "counterparty_institution",
                "direction",
                "amount_paise",
                "event_ts",
                "session_new_device",
            ]
        )

    debits = pd.DataFrame(
        {
            "txn_id": eligible["txn_id"].astype(str),
            "account_ref": eligible["payer_account_ref"].astype(str),
            "counterparty_ref": eligible["payee_account_ref"].astype(str),
            "counterparty_institution": eligible["payee_institution"].astype(str),
            "direction": "DEBIT",
            "amount_paise": eligible["amount_paise"].astype(int),
            "event_ts": eligible["event_ts"],
            "session_new_device": eligible["session_new_device"].astype(bool)
            if "session_new_device" in eligible.columns
            else False,
        }
    )
    credit_df = pd.DataFrame(
        {
            "txn_id": eligible["txn_id"].astype(str),
            "account_ref": eligible["payee_account_ref"].astype(str),
            "counterparty_ref": eligible["payer_account_ref"].astype(str),
            "counterparty_institution": eligible["payer_institution"].astype(str),
            "direction": "CREDIT",
            "amount_paise": eligible["amount_paise"].astype(int),
            "event_ts": eligible["event_ts"],
            "session_new_device": False,
        }
    )
    return pd.concat([debits, credit_df], ignore_index=True)


def build_mule_feature_dataset(
    *,
    txns_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    cutoff_ts: datetime,
) -> pd.DataFrame:
    """Build point-in-time account-level mule features strictly bounded by `cutoff_ts`."""
    ledger = _prepare_account_ledger(txns_df, cutoff_ts)
    grouped = {str(k): grp for k, grp in ledger.groupby("account_ref")} if not ledger.empty else {}
    empty_df = ledger.iloc[0:0]

    rows: list[dict[str, Any]] = []
    for arow in accounts_df.itertuples(index=False):
        acct_ref = str(arow.account_ref)
        acct_txns = grouped.get(acct_ref, empty_df)
        opened_at = (
            arow.opened_at.to_pydatetime() if hasattr(arow.opened_at, "to_pydatetime") else arow.opened_at
        )

        acc_f = compute_account_level_features(
            opened_at=opened_at,
            declared_monthly_credit_paise=int(arow.declared_monthly_credit_paise),
            acct_txns=acct_txns,
            cutoff_ts=cutoff_ts,
        )
        fan_f = compute_fan_in_out_features(acct_txns=acct_txns, cutoff_ts=cutoff_ts)
        pt_f = compute_pass_through_features(acct_txns=acct_txns, cutoff_ts=cutoff_ts)
        tmp_f = compute_temporal_mule_features(acct_txns=acct_txns, cutoff_ts=cutoff_ts)
        rel_f = compute_counterparty_relationship_features(
            account_ref=acct_ref,
            rels_df=rels_df,
            cutoff_ts=cutoff_ts,
        )

        # Fields the backend MuleFeatureVector owns are computed with the serving definitions,
        # overriding the AI analytic variants (no train/serve skew for the shared fields).
        vec = compute_serving_mule_vector(
            ledger_rows_to_txns(acct_txns),
            opened_at=opened_at,
            expected_monthly_credit_paise=int(arow.declared_monthly_credit_paise),
            now=cutoff_ts,
        )
        serving = {f: getattr(vec, f) for f in SERVING_MULE_FIELDS}
        serving["incoming_amount_30d_paise"] = vec.credits_30d_paise

        rows.append(
            {
                "account_ref": acct_ref,
                "institution": str(arow.institution),
                "persona": str(arow.persona),
                "cutoff_ts": cutoff_ts,
                "feature_schema_version": MULE_FEATURE_SCHEMA_VERSION,
                "is_mule_account": int(arow.is_mule_account),
                "is_hard_negative": bool(arow.is_hard_negative),
                "mule_typology": str(arow.mule_typology),
                **acc_f,
                **fan_f,
                **pt_f,
                **tmp_f,
                **rel_f,
                **serving,
            }
        )
    return pd.DataFrame(rows)


def row_to_mule_feature_vector(row: dict[str, Any]) -> MuleFeatureVector:
    """Project an AI mule feature row onto Part 1's canonical `MuleFeatureVector`."""
    return MuleFeatureVector(
        account_age_days=int(row["account_age_days"]),
        credits_24h_count=int(row["credits_24h_count"]),
        credits_24h_paise=int(row["credits_24h_paise"]),
        distinct_payers_24h=int(row["distinct_payers_24h"]),
        distinct_payer_banks_24h=int(row["distinct_payer_banks_24h"]),
        pass_through_ratio_1h=row.get("pass_through_ratio_1h"),
        median_dwell_minutes=row.get("median_dwell_minutes"),
        credits_30d_paise=int(row["incoming_amount_30d_paise"]),
        declared_ratio_30d=row.get("declared_ratio_30d"),
        dormant_reactivated=bool(row["dormant_reactivated"]),
        new_device_before_burst=bool(row["new_device_before_burst"]),
    )
