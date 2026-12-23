"""Mule network topology and laundering typology generators."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np

from ai.simulation.scamworld.normal_behaviour import SyntheticAccount


def designate_and_generate_mule_networks(
    rng: np.random.Generator,
    *,
    accounts: list[SyntheticAccount],
    start_ts: datetime,
    num_days: int,
    mule_fraction: float = 0.08,
    dwell_scale: float = 1.0,
    amount_scale: float = 1.0,
) -> tuple[list[SyntheticAccount], list[dict[str, Any]]]:
    """Designate synthetic mule accounts and simulate 5 distinct laundering typologies."""
    candidates = [a for a in accounts if not a.verified_merchant and not a.is_hard_negative]
    n_mules = max(10, min(len(candidates) // 2, int(len(accounts) * mule_fraction)))
    chosen = [candidates[int(idx)] for idx in rng.choice(len(candidates), size=n_mules, replace=False)]

    typologies = ["FAN_IN", "FAN_OUT", "SCATTER_GATHER", "DORMANT_REACTIVATED", "SLOW_AND_LOW"]
    for i, m in enumerate(chosen):
        m.is_mule_account = True
        m.mule_typology = typologies[i % len(typologies)]
        if m.mule_typology == "DORMANT_REACTIVATED":
            m.is_dormant_candidate = True  # no activity in the 90 days before its burst
            m.account_age_days = max(m.account_age_days, 180)
        elif m.mule_typology in ("FAN_IN", "FAN_OUT"):
            m.account_age_days = int(rng.integers(5, 45))
        # opened_at is what every feature (backend included) derives age from; keep them in sync.
        m.opened_at = start_ts - timedelta(days=m.account_age_days)

    non_mules = [a for a in accounts if not a.is_mule_account]
    txns: list[dict[str, Any]] = []

    def _emit(
        ts: datetime,
        payer: SyntheticAccount,
        payee: SyntheticAccount,
        amt: int,
        tag: str,
        *,
        new_dev: bool = False,
    ) -> None:
        txns.append(
            {
                "event_ts": ts,
                "payer_account_ref": payer.account_ref,
                "payee_account_ref": payee.account_ref,
                "payer_institution": payer.institution,
                "payee_institution": payee.institution,
                "amount_paise": max(5_000, amt),
                "currency": "INR",
                "rail": "UPI" if amt < 1_000_000 else "IMPS",
                "channel": "MOBILE_APP",
                "device_id": payer.primary_device_id,
                "mobile_id": payer.primary_mobile_id,
                "liquidity_event_72h": False,
                "session_on_active_call": False,
                "session_call_duration_seconds": 0,
                "session_screen_share_active": False,
                "session_remote_access_app": False,
                "session_new_device": new_dev,
                "trusted_contact_active": False,
                "unusual_contact_context": False,
                "scenario_tag": tag,
                "ground_truth_label": "MULE_TRANSFER",
                "is_hard_negative": False,
            }
        )

    for m in chosen:
        day_offset = int(rng.integers(2, max(3, num_days - 3)))
        base_ts = start_ts + timedelta(days=day_offset, hours=int(rng.integers(4, 16)))

        if m.mule_typology == "FAN_IN":
            senders = [
                non_mules[int(idx)]
                for idx in rng.choice(
                    len(non_mules), size=min(int(rng.integers(6, 12)), len(non_mules)), replace=False
                )
            ]
            total_in = 0
            for idx, s in enumerate(senders):
                amt = int(rng.integers(150_000, 1_200_000) * amount_scale)
                total_in += amt
                _emit(base_ts + timedelta(minutes=idx * 8), s, m, amt, "mule_fan_in_credit")
            # Rapid consolidation out
            downstream = chosen[int(rng.integers(0, len(chosen)))]
            if downstream.account_ref == m.account_ref:
                downstream = non_mules[0]
            dwell_mins = int(rng.integers(5, 28) * dwell_scale)
            _emit(
                base_ts + timedelta(minutes=len(senders) * 8 + dwell_mins),
                m,
                downstream,
                int(total_in * rng.uniform(0.88, 0.98)),
                "mule_fan_in_exit",
            )

        elif m.mule_typology == "FAN_OUT":
            src = non_mules[int(rng.integers(0, len(non_mules)))]
            in_amt = int(rng.integers(2_500_000, 9_000_000) * amount_scale)
            _emit(base_ts, src, m, in_amt, "mule_fan_out_seed")
            n_dest = int(rng.integers(4, 9))
            pool = chosen + non_mules[:5]
            dests = [
                pool[int(idx)] for idx in rng.choice(len(pool), size=min(n_dest, len(pool)), replace=False)
            ]
            split_amt = int((in_amt * 0.94) / max(1, len(dests)))
            for idx, d in enumerate(dests):
                if d.account_ref == m.account_ref:
                    continue
                dwell_mins = int(rng.integers(4, 25) * dwell_scale) + idx * 5
                _emit(base_ts + timedelta(minutes=dwell_mins), m, d, split_amt, "mule_fan_out_split")

        elif m.mule_typology == "SCATTER_GATHER":
            src = non_mules[int(rng.integers(0, len(non_mules)))]
            seed_amt = int(rng.integers(3_000_000, 8_000_000) * amount_scale)
            intermediaries = [c for c in chosen if c.account_ref != m.account_ref][:3]
            if not intermediaries:
                intermediaries = non_mules[:2]
            part = seed_amt // max(1, len(intermediaries))
            for idx, inter in enumerate(intermediaries):
                t1 = base_ts + timedelta(minutes=idx * 10)
                _emit(t1, src, inter, part, "mule_scatter_leg")
                t2 = t1 + timedelta(minutes=int(rng.integers(8, 30) * dwell_scale))
                _emit(t2, inter, m, int(part * 0.95), "mule_gather_leg")
            # Final exit
            final_dest = non_mules[int(rng.integers(0, len(non_mules)))]
            _emit(
                base_ts + timedelta(minutes=int(75 * dwell_scale)),
                m,
                final_dest,
                int(seed_amt * 0.88),
                "mule_scatter_gather_exit",
            )

        elif m.mule_typology == "DORMANT_REACTIVATED":
            # Burst after dormancy with new device
            senders = [
                non_mules[int(idx)]
                for idx in rng.choice(len(non_mules), size=min(5, len(non_mules)), replace=False)
            ]
            total_in = 0
            for idx, s in enumerate(senders):
                amt = int(rng.integers(300_000, 1_500_000) * amount_scale)
                total_in += amt
                _emit(base_ts + timedelta(minutes=idx * 12), s, m, amt, "mule_dormant_burst_in")
            exit_acct = chosen[int(rng.integers(0, len(chosen)))]
            _emit(
                base_ts + timedelta(minutes=int(70 * dwell_scale)),
                m,
                exit_acct if exit_acct.account_ref != m.account_ref else non_mules[0],
                int(total_in * 0.93),
                "mule_dormant_burst_out",
                new_dev=True,
            )

        else:  # SLOW_AND_LOW
            n_hops = int(rng.integers(4, 8))
            senders = [
                non_mules[int(idx)]
                for idx in rng.choice(len(non_mules), size=min(n_hops, len(non_mules)), replace=False)
            ]
            for idx, s in enumerate(senders):
                t_in = base_ts + timedelta(hours=idx * 18)
                amt = int(rng.integers(45_000, 190_000) * amount_scale)
                _emit(t_in, s, m, amt, "mule_slow_low_in")
                t_out = t_in + timedelta(hours=int(rng.integers(4, 14) * max(1.0, dwell_scale)))
                dest = chosen[(idx + 1) % len(chosen)]
                if dest.account_ref == m.account_ref:
                    dest = non_mules[idx % len(non_mules)]
                _emit(t_out, m, dest, int(amt * 0.90), "mule_slow_low_out")

    return chosen, txns
