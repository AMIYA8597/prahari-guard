"""APP scam scenario generators: digital-arrest coercion and investment/task scams."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np

from ai.simulation.scamworld.normal_behaviour import SyntheticAccount


def generate_app_scam_scenarios(
    rng: np.random.Generator,
    *,
    accounts: list[SyntheticAccount],
    mule_accounts: list[SyntheticAccount],
    start_ts: datetime,
    num_days: int,
    n_digital_arrest: int = 18,
    n_investment_scam: int = 18,
    amount_scale: float = 1.0,
) -> list[dict[str, Any]]:
    """Generate Digital-Arrest and Investment/Task APP scam sequences across personas."""
    if not mule_accounts:
        return []
    eligible_victims = [a for a in accounts if not a.is_mule_account and not a.verified_merchant]
    if not eligible_victims:
        return []

    txns: list[dict[str, Any]] = []

    # A. Digital-arrest-style APP scam (diverse ages/personas; never age-only!)
    victims_a = [
        eligible_victims[int(idx)]
        for idx in rng.choice(
            len(eligible_victims), size=min(n_digital_arrest, len(eligible_victims)), replace=False
        )
    ]
    for victim in victims_a:
        day_offset = int(rng.integers(3, max(4, num_days - 2)))
        base_ts = start_ts + timedelta(days=day_offset, hours=int(rng.integers(6, 18)))
        n_transfers = int(rng.integers(2, 5))
        # Select cross-institution mule beneficiaries
        mule_idxs = rng.choice(len(mule_accounts), size=min(n_transfers, len(mule_accounts)), replace=False)
        chosen_mules = [mule_accounts[int(idx)] for idx in mule_idxs]
        for hop_idx, mule in enumerate(chosen_mules):
            ts = base_ts + timedelta(minutes=int(rng.integers(12, 45)) * (hop_idx + 1))
            amt = int(rng.integers(600_000, 9_500_000) * amount_scale)
            on_call = bool(rng.random() < 0.65)
            txns.append(
                {
                    "event_ts": ts,
                    "payer_account_ref": victim.account_ref,
                    "payee_account_ref": mule.account_ref,
                    "payer_institution": victim.institution,
                    "payee_institution": mule.institution,
                    "amount_paise": max(10_000, amt),
                    "currency": "INR",
                    "rail": "IMPS" if amt >= 1_000_000 else "UPI",
                    "channel": "MOBILE_APP",
                    "device_id": victim.primary_device_id,
                    "mobile_id": victim.primary_mobile_id,
                    "liquidity_event_72h": bool(rng.random() < 0.55),
                    "session_on_active_call": on_call,
                    "session_call_duration_seconds": int(rng.integers(300, 4200)) if on_call else 0,
                    "session_screen_share_active": bool(rng.random() < 0.25),
                    "session_remote_access_app": bool(rng.random() < 0.18),
                    "session_new_device": bool(rng.random() < 0.12),
                    "trusted_contact_active": False,
                    "unusual_contact_context": bool(rng.random() < 0.55),
                    "scenario_tag": "app_digital_arrest",
                    "ground_truth_label": "APP_SCAM",
                    "is_hard_negative": False,
                }
            )

    # B. Investment / task scam (small test transfers -> small return credit -> escalating payments)
    victims_b = [
        eligible_victims[int(idx)]
        for idx in rng.choice(
            len(eligible_victims), size=min(n_investment_scam, len(eligible_victims)), replace=False
        )
    ]
    for victim in victims_b:
        day_offset = int(rng.integers(2, max(3, num_days - 3)))
        base_ts = start_ts + timedelta(days=day_offset, hours=int(rng.integers(8, 20)))
        mule_primary = mule_accounts[int(rng.integers(0, len(mule_accounts)))]
        mule_secondary = mule_accounts[int(rng.integers(0, len(mule_accounts)))]

        # Step 1: Small initial payment
        small_amt = int(rng.integers(50_000, 250_000) * amount_scale)
        txns.append(
            {
                "event_ts": base_ts,
                "payer_account_ref": victim.account_ref,
                "payee_account_ref": mule_primary.account_ref,
                "payer_institution": victim.institution,
                "payee_institution": mule_primary.institution,
                "amount_paise": max(10_000, small_amt),
                "currency": "INR",
                "rail": "UPI",
                "channel": "MOBILE_APP",
                "device_id": victim.primary_device_id,
                "mobile_id": victim.primary_mobile_id,
                "liquidity_event_72h": False,
                "session_on_active_call": False,
                "session_call_duration_seconds": 0,
                "session_screen_share_active": False,
                "session_remote_access_app": False,
                "session_new_device": False,
                "trusted_contact_active": False,
                "unusual_contact_context": bool(rng.random() < 0.20),
                "scenario_tag": "app_investment_initial",
                "ground_truth_label": "APP_SCAM",
                "is_hard_negative": False,
            }
        )
        # Step 2: Small hook return credit from mule (legitimate-looking bait)
        txns.append(
            {
                "event_ts": base_ts + timedelta(hours=2),
                "payer_account_ref": mule_primary.account_ref,
                "payee_account_ref": victim.account_ref,
                "payer_institution": mule_primary.institution,
                "payee_institution": victim.institution,
                "amount_paise": int(small_amt * 1.25),
                "currency": "INR",
                "rail": "UPI",
                "channel": "API",
                "device_id": mule_primary.primary_device_id,
                "mobile_id": mule_primary.primary_mobile_id,
                "liquidity_event_72h": False,
                "session_on_active_call": False,
                "session_call_duration_seconds": 0,
                "session_screen_share_active": False,
                "session_remote_access_app": False,
                "session_new_device": False,
                "trusted_contact_active": False,
                "unusual_contact_context": False,
                "scenario_tag": "app_investment_hook_return",
                "ground_truth_label": "MULE_TRANSFER",
                "is_hard_negative": False,
            }
        )
        # Step 3: Escalating transfers to multiple beneficiaries
        for step_idx, mult in enumerate((3.5, 10.0, 22.0), start=1):
            target = mule_primary if step_idx == 1 else mule_secondary
            esc_amt = int(small_amt * mult)
            txns.append(
                {
                    "event_ts": base_ts + timedelta(hours=4 + step_idx * 3),
                    "payer_account_ref": victim.account_ref,
                    "payee_account_ref": target.account_ref,
                    "payer_institution": victim.institution,
                    "payee_institution": target.institution,
                    "amount_paise": max(25_000, esc_amt),
                    "currency": "INR",
                    "rail": "UPI" if esc_amt < 1_000_000 else "IMPS",
                    "channel": "MOBILE_APP",
                    "device_id": victim.primary_device_id,
                    "mobile_id": victim.primary_mobile_id,
                    "liquidity_event_72h": bool(step_idx == 3 and rng.random() < 0.35),
                    "session_on_active_call": bool(rng.random() < 0.15),
                    "session_call_duration_seconds": int(rng.integers(120, 900)) if step_idx == 3 else 0,
                    "session_screen_share_active": False,
                    "session_remote_access_app": False,
                    "session_new_device": False,
                    "trusted_contact_active": False,
                    "unusual_contact_context": bool(rng.random() < 0.30),
                    "scenario_tag": "app_investment_escalation",
                    "ground_truth_label": "APP_SCAM",
                    "is_hard_negative": False,
                }
            )

    return txns
