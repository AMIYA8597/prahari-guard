"""Regression tests for the training-integrity fixes (calibration, leakage, parity, determinism)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from ai.calibration.calibrator import fit_and_compare_calibrators
from ai.calibration.evaluation import expected_calibration_error
from ai.evaluation.leakage_checks import (
    check_payer_training_integrity,
    label_derived_columns,
)
from ai.evaluation.temporal_evaluation import temporal_train_val_cal_test_split
from ai.evaluation.threshold_analysis import lowest_threshold_with_at_most, select_threshold_profiles
from ai.features.mule.builder import _prepare_account_ledger
from ai.features.mule.serving_parity import compute_serving_mule_vector, ledger_rows_to_txns
from ai.features.payer.builder import build_offline_payer_feature_dataset
from ai.features.versioning import PAYER_MODEL_NUMERIC_FEATURES
from ai.models.mule.model import MuleXGBoostModel
from ai.reproducibility import AI_ROOT, sha256_file
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.ports.feature_store import (
    AccountRegistration,
    FeatureReadQuery,
    PaymentAttemptEvent,
    TransactionFeatureEvent,
)

T0 = datetime(2026, 11, 3, 6, 0, tzinfo=UTC)
TENANT = uuid.UUID("00000000-0000-7000-8000-000000000001")


@pytest.fixture(scope="module")
def small_world() -> Any:
    return generate_scamworld_dataset(ScamWorldConfig(seed=11, num_accounts=160, num_days=14))


# ---------------------------------------------------------------- calibration (finding 5)


def test_calibrator_selects_out_of_fold_and_reports_holdout_ece() -> None:
    rng = np.random.default_rng(0)
    y_cal = (rng.random(400) < 0.2).astype(int)
    raw_cal = np.clip(0.3 * y_cal + rng.normal(0.3, 0.15, 400), 0, 1)
    y_val = (rng.random(300) < 0.2).astype(int)
    raw_val = np.clip(0.3 * y_val + rng.normal(0.3, 0.15, 300), 0, 1)

    cal, meta, cmp_dict = fit_and_compare_calibrators(
        raw_cal=raw_cal,
        y_cal=y_cal,
        model_version="m",
        dataset_version="d",
        calibrator_version="c",
        raw_holdout=raw_val,
        y_holdout=y_val,
        holdout_name="val",
    )
    assert meta.evaluation_split == "holdout:val"
    # The reported ECE is measured on rows the calibrator never saw ...
    assert meta.ece == pytest.approx(expected_calibration_error(y_val, cal.predict_proba(raw_val)))
    # ... and isotonic is no longer scored in-sample (where its ECE is ~0 by construction).
    in_sample = (
        expected_calibration_error(y_cal, cal.predict_proba(raw_cal)) if cal.method == "isotonic" else None
    )
    assert cmp_dict["isotonic_oof"]["ece"] > 0.0
    if in_sample is not None:
        assert cmp_dict["isotonic_oof"]["ece"] > in_sample


# ---------------------------------------------------------------- thresholds (finding 4 / low item)


def test_threshold_budget_never_splits_a_tied_group() -> None:
    scores = np.array([0.9, 0.7, 0.7, 0.7, 0.7, 0.2, 0.2, 0.1, 0.1, 0.1])
    t = lowest_threshold_with_at_most(scores, 3)
    assert t == pytest.approx(0.9)  # admitting 0.7 would alert 5 > 3 rows
    assert int(np.sum(scores >= t)) <= 3

    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0])
    profiles = {p.profile_name: p for p in select_threshold_profiles(y, scores, alert_budget_frac=0.3)}
    assert int(np.sum(scores >= profiles["alert_budget"].threshold)) <= 3
    # A quantile threshold would have produced 0.7 here and alerted 5 rows.
    assert float(np.quantile(scores, 0.7)) == pytest.approx(0.7)


def test_unattainable_budget_is_reported_not_hidden() -> None:
    scores = np.array([1.0, 1.0, 1.0, 1.0, 0.2, 0.1, 0.1, 0.1, 0.1, 0.1])
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0])
    profiles = {p.profile_name: p for p in select_threshold_profiles(y, scores, alert_budget_frac=0.2)}
    budget = profiles["alert_budget"]
    assert budget.threshold == 1.0
    assert "NOT attainable" in budget.rationale  # 4 tied rows at 1.0 > cap of 2


# ---------------------------------------------------------------- leakage gate (finding 3)


def test_label_like_columns_are_flagged() -> None:
    assert label_derived_columns(["amount_z", "y_app_scam", "observed_status_code", "is_mule_x"]) == [
        "y_app_scam",
        "observed_status_code",
        "is_mule_x",
    ]


def test_truncation_invariance_catches_label_leakage(small_world: Any) -> None:
    ds = small_world
    kw = {"include_payee_risk_snapshot": True, "serving_parity": True}
    feats = build_offline_payer_feature_dataset(ds.transactions_df, ds.accounts_df, **kw)
    sp = temporal_train_val_cal_test_split(feats)
    frames = {"train": sp.train, "val": sp.val, "cal": sp.cal, "test": sp.test}
    honest = check_payer_training_integrity(
        split_frames=frames,
        feature_columns=PAYER_MODEL_NUMERIC_FEATURES,
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        full_feature_df=feats,
        builder_kwargs=kw,
    )
    assert honest["passed"], honest

    # Re-introduce the old bug: a payee score that depends on the payee's label.
    leaky = feats.copy()
    mule_refs = set(ds.accounts_df.loc[ds.accounts_df["is_mule_account"], "account_ref"])
    leaky.loc[leaky["payee_ref"].isin(mule_refs), "payee_local_mule_score"] = 0.85
    report = check_payer_training_integrity(
        split_frames=frames,
        feature_columns=PAYER_MODEL_NUMERIC_FEATURES,
        txns_df=ds.transactions_df,
        accounts_df=ds.accounts_df,
        full_feature_df=leaky,
        builder_kwargs=kw,
    )
    assert not report["passed"]
    assert not report["checks"]["truncation_invariance"]["passed"]


# ---------------------------------------------------------------- payer serving parity (findings 6, 7)


def _mini_txns(rows: list[tuple[str, str, datetime]]) -> tuple[pd.DataFrame, pd.DataFrame]:
    txns = pd.DataFrame(
        [
            {
                "txn_id": f"T{i:03d}",
                "event_ts": ts,
                "payer_account_ref": payer,
                "payee_account_ref": payee,
                "payer_institution": "PRBA",
                "payee_institution": "PRBB",
                "amount_paise": 100_000 + i,
                "ground_truth_label": "LEGITIMATE",
                "is_hard_negative": False,
                "observed_label": "NONE",
            }
            for i, (payer, payee, ts) in enumerate(rows)
        ]
    )
    txns["event_ts"] = pd.to_datetime(txns["event_ts"], utc=True)
    refs = sorted({r for p, q, _ in rows for r in (p, q)})
    accts = pd.DataFrame(
        {
            "account_ref": refs,
            "persona": "salaried_employee",
            "opened_at": pd.Timestamp(T0 - timedelta(days=400)),
            "declared_monthly_credit_paise": 5_000_000,
            "account_type_class": "INDIVIDUAL",
            "verified_merchant": False,
            "is_mule_account": False,
            "observed_status": "UNREPORTED",
            "observed_at": pd.NaT,
        }
    )
    return txns, accts


def _backend_new_payees(rows: list[tuple[str, str, datetime]]) -> list[int]:
    """new_payees_7d read from the backend in-memory store before each attempt is recorded."""
    store = InMemoryFeatureStore()
    seen: set[tuple[str, str]] = set()
    out: list[int] = []

    async def run() -> None:
        for payer, payee, ts in rows:
            pid = uuid.uuid5(uuid.NAMESPACE_URL, payer)
            res = await store.read_scoring_features(
                FeatureReadQuery(
                    tenant_id=TENANT,
                    payer_account_id=pid,
                    payer_customer_id=pid,
                    payee_bidx=payee.encode(),
                    payee_net_id=None,
                    now=ts,
                )
            )
            out.append(int(res.features.new_payees_7d or 0))
            await store.record_payment_attempt(
                PaymentAttemptEvent(
                    tenant_id=TENANT,
                    payer_account_id=pid,
                    decision_id=uuid.uuid4(),
                    amount_paise=1,
                    payee_bidx=payee.encode(),
                    at=ts,
                    is_new_payee=(payer, payee) not in seen,
                )
            )
            seen.add((payer, payee))

    asyncio.run(run())
    return out


def test_new_payees_7d_matches_backend_store() -> None:
    rows = [
        ("P", "A", T0),
        ("P", "A", T0 + timedelta(hours=1)),
        ("P", "B", T0 + timedelta(hours=2)),
        ("P", "C", T0 + timedelta(days=8)),
    ]
    txns, accts = _mini_txns(rows)
    feats = build_offline_payer_feature_dataset(
        txns, accts, include_payee_risk_snapshot=True, serving_parity=True
    ).sort_values("txn_id")
    # Old AI definition counted distinct payees *paid* in 7d (would give 2 for the B payment).
    assert feats["new_payees_7d"].tolist() == [0, 1, 1, 0]
    assert feats["new_payees_7d"].tolist() == _backend_new_payees(rows)


def test_payee_mule_score_is_label_free_and_freshness_matches_serving() -> None:
    rows = [("P", "A", T0), ("Q", "A", T0 + timedelta(hours=1)), ("P", "B", T0 + timedelta(hours=2))]
    txns, accts = _mini_txns(rows)
    kw = {"include_payee_risk_snapshot": True, "serving_parity": True}
    base = build_offline_payer_feature_dataset(txns, accts, **kw).sort_values("txn_id")
    accts_labelled = accts.assign(
        is_mule_account=True,
        observed_status="CONFIRMED_MULE",
        observed_at=pd.Timestamp(T0 - timedelta(days=1)),
    )
    relabelled = build_offline_payer_feature_dataset(txns, accts_labelled, **kw).sort_values("txn_id")

    scores = base["payee_local_mule_score"].tolist()
    assert scores[0] is None or np.isnan(scores[0])  # A has no transaction yet -> nothing served
    assert scores[1] is not None  # refreshed after A's first credit
    assert 0.0 <= scores[1] <= 1.0
    pd.testing.assert_series_equal(
        base["payee_local_mule_score"].reset_index(drop=True),
        relabelled["payee_local_mule_score"].reset_index(drop=True),
    )
    assert base["beneficiary_risk_freshness_hours"].isna().all()  # provider never passes computed_at


# ---------------------------------------------------------------- mule serving parity (finding 9)


def test_serving_mule_vector_matches_backend_memory_store(small_world: Any) -> None:
    ds = small_world
    cutoff = ds.config.start_ts + timedelta(days=10)
    ledger = _prepare_account_ledger(ds.transactions_df, cutoff)
    store = InMemoryFeatureStore()
    accts = ds.accounts_df.set_index("account_ref")
    mule_refs = set(ds.accounts_df.loc[ds.accounts_df["is_mule_account"], "account_ref"])
    refs = sorted(set(sorted(ledger["account_ref"].unique())[:40]) | mule_refs)  # each account once
    for ref in refs:
        aid = uuid.uuid5(uuid.NAMESPACE_URL, ref)
        meta = accts.loc[ref]
        store.register_account(
            AccountRegistration(
                tenant_id=TENANT,
                account_id=aid,
                account_bidx=ref.encode(),
                opened_at=meta["opened_at"].to_pydatetime(),
                expected_monthly_credit_paise=int(meta["declared_monthly_credit_paise"]),
            )
        )
        rows = ledger[ledger["account_ref"] == ref]
        txns = ledger_rows_to_txns(rows)
        for t in txns:
            store.record_transaction(
                TransactionFeatureEvent(
                    tenant_id=TENANT,
                    account_id=aid,
                    occurred_at=t.occurred_at,
                    direction=t.direction,
                    amount_paise=t.amount_paise,
                    counterparty_bidx=(t.counterparty or "").encode() or None,
                    counterparty_bank_code=t.counterparty_bank,
                    device_changed_before=t.device_changed_before,
                )
            )
        ours = compute_serving_mule_vector(
            txns,
            opened_at=meta["opened_at"].to_pydatetime(),
            expected_monthly_credit_paise=int(meta["declared_monthly_credit_paise"]),
            now=cutoff,
        )
        theirs = asyncio.run(store.compute_mule_features(tenant_id=TENANT, account_id=aid, now=cutoff))
        assert ours == theirs, ref


# ---------------------------------------------------------------- determinism (finding 8)


_GRAPH_STATS_SCRIPT = """
import hashlib, sys
from datetime import timedelta
from ai.features.graph.graph_stats import compute_graph_statistics
from ai.simulation.scamworld.generator import ScamWorldConfig, generate_scamworld_dataset
ds = generate_scamworld_dataset(ScamWorldConfig(seed=5, num_accounts=120, num_days=10))
g = compute_graph_statistics(txns_df=ds.transactions_df, accounts_df=ds.accounts_df,
    rels_df=ds.relationships_df, cutoff_ts=ds.config.start_ts + timedelta(days=10))
g = g.sort_values("account_ref").reset_index(drop=True)
sys.stdout.write(hashlib.sha256(g.to_csv(index=False).encode()).hexdigest())
"""


def test_graph_stats_identical_across_hash_seeds() -> None:
    digests = set()
    for hash_seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run(  # noqa: S603  # fixed interpreter + inline script, no user input
            [sys.executable, "-c", _GRAPH_STATS_SCRIPT],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(AI_ROOT.parent),
            check=True,
            timeout=600,
        )
        digests.add(out.stdout.strip())
    assert len(digests) == 1


def test_set_global_seed_turns_on_torch_determinism() -> None:
    import torch  # heavy import kept local to this test

    from ai.reproducibility import set_global_seed  # imported next to its use

    set_global_seed(3)
    assert torch.are_deterministic_algorithms_enabled()


# ---------------------------------------------------------------- ScamWorld realism (finding 10)


def test_scamworld_removes_label_shortcuts(small_world: Any, tmp_path: Path) -> None:
    ds = small_world
    a, r, x = ds.accounts_df, ds.relationships_df, ds.transactions_df
    mules = set(a.loc[a["is_mule_account"], "account_ref"])

    # opened_at agrees with account_age_days for every account (mule typologies used to desync them).
    age_from_opened = (ds.config.start_ts - a["opened_at"]).dt.days
    assert (age_from_opened == a["account_age_days"]).all()

    # Shared devices / mobiles and RELATED_TO edges also exist between legitimate accounts.
    shared = r[r["dst_id"].str.contains("SHARED|FAMILY")]
    assert (~shared["src_id"].isin(mules)).any()
    assert (shared[shared["rel_type"] == "SHARED_MOBILE_IDENTIFIER"]["src_id"].isin(mules) == False).any()  # noqa: E712  # pandas elementwise
    related = r[r["rel_type"] == "RELATED_TO_ACCOUNT"]
    assert (~related["src_id"].isin(mules)).any()

    # Dormancy is not mule-only, and mules have ordinary background activity.
    assert bool((a["is_dormant_candidate"] & ~a["is_mule_account"]).any())
    assert x.loc[x["scenario_tag"] == "normal_p2p", "payer_account_ref"].isin(mules).any()

    # The persisted dataset manifest carries the generator config.
    cfg = ScamWorldConfig(seed=11, num_accounts=60, num_days=6, version="t-manifest")
    gen = generate_scamworld_dataset(
        cfg, persist=True, output_dir=tmp_path / "d", manifest_dir=tmp_path / "m"
    )
    on_disk = json.loads((tmp_path / "m" / "scamworld_t-manifest.manifest.json").read_text(encoding="utf-8"))
    assert on_disk["extra"]["scamworld_config"]["num_accounts"] == 60
    assert gen.manifest is not None


# ---------------------------------------------------------------- loaders / export (low items)


def test_mule_loader_requires_declared_feature_schema(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    x = rng.normal(size=(60, 3)).astype(np.float32)
    y = (x[:, 0] > 0).astype(int)
    m = MuleXGBoostModel(feature_names=("a", "b", "c"), params={"n_estimators": 5}).fit(
        x, y, x_val=x, y_val=y
    )
    path, _ = m.save(tmp_path / "m.json")

    m.clf.get_booster().set_attr(prahari_feature_names=None)
    m.clf.save_model(str(tmp_path / "noattr.json"))
    with pytest.raises(ValueError, match="prahari_feature_names"):
        MuleXGBoostModel.load(tmp_path / "noattr.json", expected_sha256=sha256_file(tmp_path / "noattr.json"))

    m.clf.get_booster().set_attr(prahari_feature_names=json.dumps(["a", "b"]))
    m.clf.save_model(str(tmp_path / "bad.json"))
    with pytest.raises(ValueError, match="expects 3 features"):
        MuleXGBoostModel.load(tmp_path / "bad.json", expected_sha256=sha256_file(tmp_path / "bad.json"))

    ok = MuleXGBoostModel.load(path, expected_sha256=sha256_file(path))
    assert ok.feature_names == ("a", "b", "c")


def test_payer_lightgbm_early_stops_on_average_precision() -> None:
    from ai.models.payer.model import PayerLightGBMModel  # imported next to its use

    rng = np.random.default_rng(1)
    n = 3000
    x = rng.normal(size=(n, len(PAYER_MODEL_NUMERIC_FEATURES))).astype(np.float32)
    y = (x[:, 0] + 0.5 * x[:, 1] + rng.normal(0, 1.0, n) > 2.6).astype(int)
    spw = float(np.sum(y == 0)) / float(np.sum(y == 1))
    m = PayerLightGBMModel(params={"scale_pos_weight": spw}).fit(
        x[:2000], y[:2000], x_val=x[2000:], y_val=y[2000:]
    )
    # Only PR-AUC is tracked, and training is not cut off after the first tree by a logloss
    # that a positive-class weight makes worse from round one.
    assert list(m.clf.evals_result_["valid_0"].keys()) == ["average_precision"]
    assert m.clf.best_iteration_ > 1


def test_export_parity_uses_real_rows_with_missing_values() -> None:
    from ai.scripts.export_models import real_feature_rows  # script module, imported on use

    rows = real_feature_rows(n_rows=64, seed=3)
    assert rows.shape == (64, len(PAYER_MODEL_NUMERIC_FEATURES))
    assert np.isnan(rows).any()  # real rows exercise the missing-value branches N(0,1) never hits
