"""Normal legitimate transactions and realistic hard-negative generators for ScamWorld."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from ai.simulation.scamworld.personas import PERSONA_SPECS, SIMULATED_INSTITUTIONS


@dataclass(slots=True)
class SyntheticAccount:
    account_ref: str
    customer_ref: str
    institution: str
    persona: str
    birth_year: int
    opened_at: datetime
    account_age_days: int
    account_type_class: str
    verified_merchant: bool
    declared_monthly_credit_paise: int
    primary_device_id: str
    primary_mobile_id: str
    known_payees: list[str]
    is_dormant_candidate: bool = False
    reactivation_day: int | None = None
    is_mule_account: bool = False
    mule_typology: str = "NONE"
    is_hard_negative: bool = False


def build_synthetic_accounts(
    rng: np.random.Generator,
    *,
    num_accounts: int,
    start_ts: datetime,
) -> list[SyntheticAccount]:
    """Create synthetic accounts distributed across simulated institutions and personas."""
    inst_ids = [i.institution_id for i in SIMULATED_INSTITUTIONS]
    inst_weights = np.array([i.population_weight for i in SIMULATED_INSTITUTIONS], dtype=float)
    inst_weights /= inst_weights.sum()

    persona_names = list(PERSONA_SPECS.keys())
    persona_weights = np.array([PERSONA_SPECS[p].population_weight for p in persona_names], dtype=float)
    persona_weights /= persona_weights.sum()

    accounts: list[SyntheticAccount] = []
    for idx in range(num_accounts):
        inst = str(rng.choice(inst_ids, p=inst_weights))
        persona_name = str(rng.choice(persona_names, p=persona_weights))
        spec = PERSONA_SPECS[persona_name]
        age_years = int(rng.integers(spec.age_min, spec.age_max + 1))
        birth_year = start_ts.year - age_years
        acct_age_days = int(rng.integers(5, 1800))
        opened_at = start_ts - timedelta(days=acct_age_days)

        acct_ref = f"{inst}_ACCT_{idx:06d}"
        cust_ref = f"{inst}_CUST_{idx:06d}"
        dev_id = f"DEV_{idx:06d}"
        mob_id = f"MOB_{idx:06d}"
        accounts.append(
            SyntheticAccount(
                account_ref=acct_ref,
                customer_ref=cust_ref,
                institution=inst,
                persona=persona_name,
                birth_year=birth_year,
                opened_at=opened_at,
                account_age_days=acct_age_days,
                account_type_class=spec.account_type_class,
                verified_merchant=spec.verified_merchant,
                declared_monthly_credit_paise=spec.declared_monthly_credit_paise,
                primary_device_id=dev_id,
                primary_mobile_id=mob_id,
                known_payees=[],
            )
        )

    # Wire deterministic initial known-payee pools
    all_refs = [a.account_ref for a in accounts]
    for acct in accounts:
        k = int(rng.integers(3, 10))
        chosen = rng.choice(all_refs, size=min(k, len(all_refs)), replace=False)
        acct.known_payees = [str(r) for r in chosen if str(r) != acct.account_ref]
    return accounts


MULE_BACKGROUND_RATE = 0.5
"""Everyday-activity rate of non-dormant mule accounts relative to their persona."""
DORMANT_LEGIT_FRACTION = 0.03
"""Share of accounts that are legitimately dormant and reactivate inside the window."""
PRE_WINDOW_DAYS = 60
"""Days of light history generated before ``start_ts`` for every non-dormant account."""


def _plain_txn(
    *,
    ts: datetime,
    payer: SyntheticAccount,
    payee: SyntheticAccount,
    amount_paise: int,
    scenario: str,
    label: str,
    new_device: bool = False,
) -> dict[str, Any]:
    """An ordinary mobile UPI/IMPS transfer with no scam-session signals."""
    return {
        "event_ts": ts,
        "payer_account_ref": payer.account_ref,
        "payee_account_ref": payee.account_ref,
        "payer_institution": payer.institution,
        "payee_institution": payee.institution,
        "amount_paise": amount_paise,
        "currency": "INR",
        "rail": "UPI" if amount_paise < 10_000_000 else "IMPS",
        "channel": "MOBILE_APP",
        "device_id": payer.primary_device_id,
        "mobile_id": payer.primary_mobile_id,
        "liquidity_event_72h": False,
        "session_on_active_call": False,
        "session_call_duration_seconds": 0,
        "session_screen_share_active": False,
        "session_remote_access_app": False,
        "session_new_device": new_device,
        "trusted_contact_active": False,
        "unusual_contact_context": False,
        "scenario_tag": scenario,
        "ground_truth_label": label,
        "is_hard_negative": label == "HARD_NEGATIVE",
    }


def _ist_to_utc(day_start_utc: datetime, hour_ist: float) -> datetime:
    # IST = UTC + 5h30m
    ist_dt = day_start_utc + timedelta(hours=hour_ist) - timedelta(hours=5, minutes=30)
    return ist_dt.astimezone(UTC)


def generate_normal_and_hard_negative_txns(
    rng: np.random.Generator,
    *,
    accounts: list[SyntheticAccount],
    start_ts: datetime,
    num_days: int,
    hard_negative_spike_mult: float = 1.0,
) -> list[dict[str, Any]]:
    """Generate baseline normal traffic plus realistic hard-negative cohorts."""
    acct_map = {a.account_ref: a for a in accounts}
    merchants = [a for a in accounts if PERSONA_SPECS[a.persona].high_fan_in_legit]
    individuals = [a for a in accounts if not PERSONA_SPECS[a.persona].high_fan_in_legit]
    if not merchants:
        merchants = accounts[: max(1, len(accounts) // 10)]

    txns: list[dict[str, Any]] = []

    # 0a. Legitimate dormant accounts that reactivate inside the window (hard negatives that share
    #     the dormant-reactivated signal with DORMANT_REACTIVATED mules: returning NRIs, pension
    #     arrears, refunds). They are silent before their reactivation day, then behave normally.
    dormant_pool = [
        a for a in individuals if not a.is_mule_account and not a.is_hard_negative and not a.verified_merchant
    ]
    n_dormant_legit = min(len(dormant_pool), max(3, int(len(accounts) * DORMANT_LEGIT_FRACTION)))
    for idx in rng.choice(len(dormant_pool), size=n_dormant_legit, replace=False):
        d = dormant_pool[int(idx)]
        d.is_dormant_candidate = True
        d.is_hard_negative = True
        d.account_age_days = max(d.account_age_days, int(rng.integers(180, 1500)))
        d.opened_at = start_ts - timedelta(days=d.account_age_days)
        d.reactivation_day = int(rng.integers(2, max(3, num_days - 2)))
    awake = [a for a in accounts if not a.is_dormant_candidate]

    def _active_on(acct: SyntheticAccount, day: int) -> bool:
        if not acct.is_dormant_candidate:
            return True
        return acct.reactivation_day is not None and day >= acct.reactivation_day

    # 0b. Light pre-window history (60 days before start) for every non-dormant account, so that
    #     "no activity in the last 90 days" is a property of genuinely dormant accounts only.
    for acct in accounts:
        if acct.is_dormant_candidate:
            continue
        for _ in range(int(rng.integers(1, 4))):
            ts = start_ts - timedelta(
                days=int(rng.integers(1, PRE_WINDOW_DAYS)), hours=int(rng.integers(3, 17))
            )
            payee = awake[int(rng.integers(0, len(awake)))]
            if payee.account_ref == acct.account_ref:
                continue
            txns.append(
                _plain_txn(
                    ts=ts,
                    payer=acct,
                    payee=payee,
                    amount_paise=int(
                        max(500, rng.lognormal(np.log(PERSONA_SPECS[acct.persona].median_txn_paise), 0.6))
                    ),
                    scenario="pre_window_history",
                    label="LEGITIMATE",
                )
            )

    # 1. Daily normal activity per persona (merchant payments, utilities, family support, salary).
    #    Mules keep a (reduced) everyday footprint too: real mule accounts are often lived-in.
    for day in range(num_days):
        day_ts = start_ts + timedelta(days=day)
        is_salary_day = day % 30 in (0, 1, 28, 29)
        is_festival_window = day % 30 in (14, 15, 16)

        for acct in accounts:
            if not _active_on(acct, day):
                continue
            spec = PERSONA_SPECS[acct.persona]
            mule_mult = MULE_BACKGROUND_RATE if acct.is_mule_account else 1.0
            rate = spec.daily_txn_rate * (1.25 if is_festival_window else 1.0) * mule_mult
            n_txns = int(rng.poisson(rate * 0.45))
            for _ in range(n_txns):
                hour_ist = float(
                    np.clip(rng.normal(spec.active_hour_ist_mean, spec.active_hour_ist_std), 6.0, 23.2)
                )
                ts = _ist_to_utc(day_ts, hour_ist) + timedelta(minutes=int(rng.integers(0, 60)))
                is_new = bool(rng.random() < spec.new_payee_prob)
                if is_new or not acct.known_payees:
                    payee = awake[int(rng.integers(0, len(awake)))]
                    while payee.account_ref == acct.account_ref:
                        payee = awake[int(rng.integers(0, len(awake)))]
                else:
                    payee = acct_map[str(rng.choice(acct.known_payees))]
                    if not _active_on(payee, day):
                        continue

                amt = int(max(500, rng.lognormal(np.log(spec.median_txn_paise), 0.75)))
                scenario = "festival_spending" if is_festival_window and rng.random() < 0.25 else "normal_p2p"
                rail = "UPI" if amt < 10_000_000 else str(rng.choice(["IMPS", "NEFT"]))
                txns.append(
                    {
                        "event_ts": ts,
                        "payer_account_ref": acct.account_ref,
                        "payee_account_ref": payee.account_ref,
                        "payer_institution": acct.institution,
                        "payee_institution": payee.institution,
                        "amount_paise": amt,
                        "currency": "INR",
                        "rail": rail,
                        "channel": "MOBILE_APP",
                        "device_id": acct.primary_device_id,
                        "mobile_id": acct.primary_mobile_id,
                        "liquidity_event_72h": False,
                        "session_on_active_call": bool(rng.random() < 0.03),
                        "session_call_duration_seconds": (
                            int(rng.integers(10, 90)) if rng.random() < 0.03 else 0
                        ),
                        "session_screen_share_active": False,
                        "session_remote_access_app": False,
                        "session_new_device": bool(rng.random() < 0.02),
                        "trusted_contact_active": bool(acct.persona == "senior_citizen_70_plus"),
                        "unusual_contact_context": False,
                        "scenario_tag": scenario,
                        "ground_truth_label": "LEGITIMATE",
                        "is_hard_negative": False,
                    }
                )

        # Salary credits on salary days
        if is_salary_day:
            salaried = [a for a in accounts if a.persona in ("salaried_employee", "gig_worker")]
            for emp in salaried[: max(1, len(salaried) // 2)]:
                employer = merchants[int(rng.integers(0, len(merchants)))]
                if employer.account_ref == emp.account_ref:
                    continue
                salary_amt = int(
                    PERSONA_SPECS[emp.persona].declared_monthly_credit_paise * rng.uniform(0.75, 1.05)
                )
                txns.append(
                    {
                        "event_ts": _ist_to_utc(day_ts, float(rng.uniform(9.5, 11.5))),
                        "payer_account_ref": employer.account_ref,
                        "payee_account_ref": emp.account_ref,
                        "payer_institution": employer.institution,
                        "payee_institution": emp.institution,
                        "amount_paise": salary_amt,
                        "currency": "INR",
                        "rail": "NEFT",
                        "channel": "API",
                        "device_id": employer.primary_device_id,
                        "mobile_id": employer.primary_mobile_id,
                        "liquidity_event_72h": False,
                        "session_on_active_call": False,
                        "session_call_duration_seconds": 0,
                        "session_screen_share_active": False,
                        "session_remote_access_app": False,
                        "session_new_device": False,
                        "trusted_contact_active": False,
                        "unusual_contact_context": False,
                        "scenario_tag": "salary_credit",
                        "ground_truth_label": "LEGITIMATE",
                        "is_hard_negative": False,
                    }
                )

    # 1b. Dormant-legit reactivation: a few credits on the reactivation day (often a new phone),
    #     then a slow, partial spend-down — unlike a mule burst, most of the money stays.
    for d in accounts:
        if not (d.is_dormant_candidate and not d.is_mule_account and d.reactivation_day is not None):
            continue
        day_ts = start_ts + timedelta(days=d.reactivation_day)
        new_phone = bool(rng.random() < 0.5)
        senders = [awake[int(i)] for i in rng.choice(len(awake), size=int(rng.integers(1, 4)), replace=False)]
        total_in = 0
        for k, s in enumerate(senders):
            if s.account_ref == d.account_ref:
                continue
            amt = int(rng.integers(500_000, 6_000_000))
            total_in += amt
            txns.append(
                _plain_txn(
                    ts=_ist_to_utc(day_ts, float(rng.uniform(10.0, 13.0))) + timedelta(minutes=17 * k),
                    payer=s,
                    payee=d,
                    amount_paise=amt,
                    scenario="dormant_legit_reactivation_credit",
                    label="HARD_NEGATIVE",
                )
            )
        if total_in > 0:
            spend_day = min(num_days - 1, d.reactivation_day + int(rng.integers(1, 4)))
            payee = awake[int(rng.integers(0, len(awake)))]
            if payee.account_ref != d.account_ref:
                txns.append(
                    _plain_txn(
                        ts=_ist_to_utc(start_ts + timedelta(days=spend_day), float(rng.uniform(11.0, 20.0))),
                        payer=d,
                        payee=payee,
                        amount_paise=int(total_in * rng.uniform(0.15, 0.45)),
                        scenario="dormant_legit_reactivation_spend",
                        label="HARD_NEGATIVE",
                        new_device=new_phone,
                    )
                )

    # 2. Hard negatives: Kirana merchant fan-in + business settlements + high-value legitimate purchases
    hn_merchants = merchants[: max(2, int(len(merchants) * 0.4 * hard_negative_spike_mult))]
    for m in hn_merchants:
        m.is_hard_negative = True
        for day in range(0, num_days, 2):
            day_ts = start_ts + timedelta(days=day)
            n_cust = int(rng.integers(6, 14))
            senders = [
                individuals[int(idx)]
                for idx in rng.choice(len(individuals), size=min(n_cust, len(individuals)), replace=False)
            ]
            total_in = 0
            for s in senders:
                if s.account_ref == m.account_ref:
                    continue
                amt = int(rng.integers(15_000, 250_000))
                total_in += amt
                txns.append(
                    {
                        "event_ts": _ist_to_utc(day_ts, float(rng.uniform(8.0, 21.0))),
                        "payer_account_ref": s.account_ref,
                        "payee_account_ref": m.account_ref,
                        "payer_institution": s.institution,
                        "payee_institution": m.institution,
                        "amount_paise": amt,
                        "currency": "INR",
                        "rail": "UPI",
                        "channel": "MOBILE_APP",
                        "device_id": s.primary_device_id,
                        "mobile_id": s.primary_mobile_id,
                        "liquidity_event_72h": False,
                        "session_on_active_call": False,
                        "session_call_duration_seconds": 0,
                        "session_screen_share_active": False,
                        "session_remote_access_app": False,
                        "session_new_device": False,
                        "trusted_contact_active": False,
                        "unusual_contact_context": False,
                        "scenario_tag": "kirana_merchant_fan_in",
                        "ground_truth_label": "HARD_NEGATIVE",
                        "is_hard_negative": True,
                    }
                )
            # Legitimate end-of-day wholesaler settlement (longer dwell, consistent supplier)
            supplier = merchants[int(rng.integers(0, len(merchants)))]
            if supplier.account_ref != m.account_ref and total_in > 0:
                txns.append(
                    {
                        "event_ts": _ist_to_utc(day_ts, float(rng.uniform(20.5, 22.0))),
                        "payer_account_ref": m.account_ref,
                        "payee_account_ref": supplier.account_ref,
                        "payer_institution": m.institution,
                        "payee_institution": supplier.institution,
                        "amount_paise": int(total_in * rng.uniform(0.55, 0.78)),
                        "currency": "INR",
                        "rail": "IMPS",
                        "channel": "MOBILE_APP",
                        "device_id": m.primary_device_id,
                        "mobile_id": m.primary_mobile_id,
                        "liquidity_event_72h": False,
                        "session_on_active_call": False,
                        "session_call_duration_seconds": 0,
                        "session_screen_share_active": False,
                        "session_remote_access_app": False,
                        "session_new_device": False,
                        "trusted_contact_active": False,
                        "unusual_contact_context": False,
                        "scenario_tag": "business_settlement",
                        "ground_truth_label": "HARD_NEGATIVE",
                        "is_hard_negative": True,
                    }
                )

    # 3. High-value legitimate purchases / rent / family remittances / urgent transfers to new payees
    n_hv = max(25, int(len(accounts) * 0.14 * hard_negative_spike_mult))
    hv_payers = [
        individuals[int(idx)]
        for idx in rng.choice(len(individuals), size=min(n_hv, len(individuals)), replace=False)
    ]
    for payer in hv_payers:
        day_offset = int(rng.integers(2, max(3, num_days)))
        ts = _ist_to_utc(start_ts + timedelta(days=day_offset), float(rng.uniform(10.0, 22.0)))
        payee = accounts[int(rng.integers(0, len(accounts)))]
        if payee.account_ref == payer.account_ref:
            continue
        amt = int(rng.integers(800_000, 9_500_000))
        on_call = bool(rng.random() < 0.28)
        txns.append(
            {
                "event_ts": ts,
                "payer_account_ref": payer.account_ref,
                "payee_account_ref": payee.account_ref,
                "payer_institution": payer.institution,
                "payee_institution": payee.institution,
                "amount_paise": amt,
                "currency": "INR",
                "rail": "NEFT" if amt >= 5_000_000 else "IMPS",
                "channel": "NET_BANKING",
                "device_id": payer.primary_device_id,
                "mobile_id": payer.primary_mobile_id,
                "liquidity_event_72h": bool(rng.random() < 0.30),
                "session_on_active_call": on_call,
                "session_call_duration_seconds": int(rng.integers(30, 600)) if on_call else 0,
                "session_screen_share_active": bool(rng.random() < 0.04),
                "session_remote_access_app": False,
                "session_new_device": bool(rng.random() < 0.14),
                "trusted_contact_active": bool(rng.random() < 0.35),
                "unusual_contact_context": bool(rng.random() < 0.12),
                "scenario_tag": "high_value_legitimate_purchase",
                "ground_truth_label": "HARD_NEGATIVE",
                "is_hard_negative": True,
            }
        )

    return txns
