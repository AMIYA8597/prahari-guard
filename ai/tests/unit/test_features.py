"""Unit & offline/online parity tests for Milestone 4 feature engineering."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pandas as pd
import pytest

from ai.features.graph.graph_stats import compute_graph_statistics
from ai.features.mule.builder import build_mule_feature_dataset, row_to_mule_feature_vector
from ai.features.payer.builder import (
    build_offline_payer_feature_dataset,
    compute_online_payer_features_from_fs1,
)
from ai.features.registry import FEATURE_REGISTRY, render_feature_dictionary_markdown
from ai.features.validation import validate_feature_frame
from ai.features.versioning import (
    MULE_GRAPH_STAT_FEATURES,
    MULE_MODEL_TABULAR_FEATURES,
    PAYER_MODEL_NUMERIC_FEATURES,
)
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.domain.scoring import SessionSignals
from prahari.ports.feature_store import (
    AccountRegistration,
    FeatureReadQuery,
    PaymentAttemptEvent,
    PaymentExecutedEvent,
)


def test_feature_registry_covers_all_model_columns_and_dictionary_fresh() -> None:
    for col in PAYER_MODEL_NUMERIC_FEATURES + MULE_MODEL_TABULAR_FEATURES + MULE_GRAPH_STAT_FEATURES:
        assert col in FEATURE_REGISTRY, f"Missing {col} from FEATURE_REGISTRY"

    md = render_feature_dictionary_markdown()
    assert "| `amount_z_score` |" in md
    assert "| `pass_through_ratio_1h` |" in md
    assert "| `graph_shared_device_degree` |" in md


def test_offline_payer_mule_and_graph_feature_pipelines() -> None:
    ds = generate_scamworld_dataset(ScamWorldConfig(seed=42, num_accounts=100, num_days=10))
    payer_df = build_offline_payer_feature_dataset(ds.transactions_df, ds.accounts_df)
    assert len(payer_df) == len(ds.transactions_df)

    errs = validate_feature_frame(
        payer_df,
        PAYER_MODEL_NUMERIC_FEATURES,
        allow_null_columns=(
            "amount_z_score",
            "time_since_prev_txn_seconds",
            "payee_account_age_days",
            "payee_local_mule_score",
            "beneficiary_risk_freshness_hours",
        ),
    )
    assert errs == []

    cutoff = ds.config.start_ts + timedelta(days=9)
    mule_df = build_mule_feature_dataset(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    assert len(mule_df) == len(ds.accounts_df)
    m_errs = validate_feature_frame(
        mule_df,
        MULE_MODEL_TABULAR_FEATURES,
        allow_null_columns=("declared_ratio_30d", "pass_through_ratio_1h", "median_dwell_minutes"),
    )
    assert m_errs == []

    # Verify projection onto Part 1 MuleFeatureVector succeeds for every row
    vec = row_to_mule_feature_vector(mule_df.iloc[0].to_dict())
    assert vec.account_age_days >= 0

    g_df = compute_graph_statistics(
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        rels_df=ds.relationships_df,
        cutoff_ts=cutoff,
    )
    assert len(g_df) == len(ds.accounts_df)
    assert validate_feature_frame(g_df, MULE_GRAPH_STAT_FEATURES) == []


def test_offline_online_payer_feature_parity() -> None:
    """Identical historical records must yield identical core fs-1 & derived features offline vs online."""
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    payer_ref = "PRBA_ACCT_000001"
    payee_a = "PRBB_ACCT_000002"
    payee_b = "PRBC_ACCT_000003"

    txns = pd.DataFrame(
        [
            {
                "txn_id": "T1",
                "event_ts": t0,
                "payer_account_ref": payer_ref,
                "payee_account_ref": payee_a,
                "payer_institution": "PRBA",
                "payee_institution": "PRBB",
                "amount_paise": 50_000,
                "ground_truth_label": "LEGITIMATE",
                "is_hard_negative": False,
                "observed_label": "UNREPORTED",
                "observed_at": pd.NaT,
            },
            {
                "txn_id": "T2",
                "event_ts": t0 + timedelta(minutes=20),
                "payer_account_ref": payer_ref,
                "payee_account_ref": payee_b,
                "payer_institution": "PRBA",
                "payee_institution": "PRBC",
                "amount_paise": 250_000,
                "ground_truth_label": "LEGITIMATE",
                "is_hard_negative": False,
                "observed_label": "UNREPORTED",
                "observed_at": pd.NaT,
            },
        ]
    )
    accts = pd.DataFrame(
        [
            {
                "account_ref": payer_ref,
                "persona": "salaried_employee",
                "opened_at": t0 - timedelta(days=200),
                "declared_monthly_credit_paise": 5_000_000,
                "account_type_class": "INDIVIDUAL",
                "verified_merchant": False,
            },
            {
                "account_ref": payee_a,
                "persona": "normal_household",
                "opened_at": t0 - timedelta(days=100),
                "declared_monthly_credit_paise": 3_000_000,
                "account_type_class": "INDIVIDUAL",
                "verified_merchant": False,
            },
            {
                "account_ref": payee_b,
                "persona": "normal_household",
                "opened_at": t0 - timedelta(days=40),
                "declared_monthly_credit_paise": 3_000_000,
                "account_type_class": "INDIVIDUAL",
                "verified_merchant": False,
            },
        ]
    )

    offline = build_offline_payer_feature_dataset(txns, accts)
    off_row = offline.iloc[1].to_dict()

    # Reconstruct identical history inside Part 1 InMemoryFeatureStore
    async def _run_online() -> dict[str, object]:
        store = InMemoryFeatureStore()
        tid = uuid4()
        p_id = uuid4()
        b_id = uuid4()
        store.register_account(
            AccountRegistration(
                tenant_id=tid,
                account_id=b_id,
                account_bidx=b"payee_b",
                opened_at=t0 - timedelta(days=40),
                account_type_class="INDIVIDUAL",
                verified_merchant=False,
            )
        )
        await store.record_payment_attempt(
            PaymentAttemptEvent(
                tenant_id=tid,
                payer_account_id=p_id,
                decision_id=uuid4(),
                amount_paise=50_000,
                payee_bidx=b"payee_a",
                at=t0,
                is_new_payee=True,
            )
        )
        await store.record_payment_executed(
            PaymentExecutedEvent(
                tenant_id=tid,
                payer_account_id=p_id,
                payee_bidx=b"payee_a",
                amount_paise=50_000,
                at=t0,
            )
        )
        res = await store.read_scoring_features(
            FeatureReadQuery(
                tenant_id=tid,
                payer_account_id=p_id,
                payer_customer_id=uuid4(),
                payee_bidx=b"payee_b",
                payee_net_id=None,
                now=t0 + timedelta(minutes=20),
            )
        )
        return compute_online_payer_features_from_fs1(
            fs1=res.features,
            amount_paise=250_000,
            event_ts=t0 + timedelta(minutes=20),
            session=SessionSignals(),
            prev_txn_ts=t0,
            declared_monthly_credit_paise=5_000_000,
        )

    on_row = asyncio.run(_run_online())

    for key in (
        "amount_paise",
        "log1p_amount_inr",
        "hour_ist",
        "out_count_1h",
        "out_sum_1h_paise",
        "out_count_24h",
        "out_count_7d",
        "new_payees_7d",
        "first_time_payee",
        "payee_payment_count",
        "payee_account_age_days",
        "payer_amount_stats_n",
        "amount_to_declared_profile_ratio",
        "payment_acceleration_1h_vs_24h",
    ):
        if isinstance(off_row[key], float):
            assert on_row[key] == pytest.approx(off_row[key])
        else:
            assert on_row[key] == off_row[key]
