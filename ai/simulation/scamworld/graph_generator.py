"""Synthetic entity relationship generator for ScamWorld heterogeneous graphs."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np

from ai.simulation.scamworld.normal_behaviour import SyntheticAccount

HOUSEHOLD_PAIR_FRACTION = 0.10
"""Legit account pairs (as a share of legit accounts) that form a household/business cluster."""


def generate_entity_relationships(
    rng: np.random.Generator,
    *,
    accounts: list[SyntheticAccount],
    start_ts: datetime,
) -> list[dict[str, Any]]:
    """Generate pseudonymous device, mobile, institution, and shared-entity relationships."""
    rels: list[dict[str, Any]] = []
    mules = [a for a in accounts if a.is_mule_account]
    legits = [a for a in accounts if not a.is_mule_account]

    # Every account has its primary device, mobile, and institution membership
    for acct in accounts:
        seen = max(acct.opened_at, start_ts - timedelta(days=90))
        rels.append(
            {
                "src_type": "ACCOUNT",
                "src_id": acct.account_ref,
                "rel_type": "USED_DEVICE",
                "dst_type": "DEVICE",
                "dst_id": acct.primary_device_id,
                "first_seen_ts": seen,
                "last_seen_ts": start_ts + timedelta(days=30),
                "confidence": 1.0,
                "provenance": "scamworld_account_registry",
            }
        )
        rels.append(
            {
                "src_type": "ACCOUNT",
                "src_id": acct.account_ref,
                "rel_type": "SHARED_MOBILE_IDENTIFIER",
                "dst_type": "MOBILE_IDENTIFIER",
                "dst_id": acct.primary_mobile_id,
                "first_seen_ts": seen,
                "last_seen_ts": start_ts + timedelta(days=30),
                "confidence": 1.0,
                "provenance": "scamworld_kyc_pseudonym",
            }
        )
        rels.append(
            {
                "src_type": "ACCOUNT",
                "src_id": acct.account_ref,
                "rel_type": "BELONGS_TO_INSTITUTION",
                "dst_type": "INSTITUTION",
                "dst_id": acct.institution,
                "first_seen_ts": acct.opened_at,
                "last_seen_ts": start_ts + timedelta(days=30),
                "confidence": 1.0,
                "provenance": "scamworld_institution_map",
            }
        )

    # Mule rings frequently share emulator/burner devices or mobile identifiers (realistic signal, not 100%)
    for i in range(0, len(mules) - 1, 2):
        m1, m2 = mules[i], mules[i + 1]
        if rng.random() < 0.65:
            shared_dev = f"DEV_SHARED_M_{i // 2:04d}"
            t0 = start_ts + timedelta(days=int(rng.integers(0, 5)))
            for m in (m1, m2):
                rels.append(
                    {
                        "src_type": "ACCOUNT",
                        "src_id": m.account_ref,
                        "rel_type": "USED_DEVICE",
                        "dst_type": "DEVICE",
                        "dst_id": shared_dev,
                        "first_seen_ts": t0,
                        "last_seen_ts": t0 + timedelta(days=15),
                        "confidence": 0.92,
                        "provenance": "scamworld_device_telemetry",
                    }
                )
            rels.append(
                {
                    "src_type": "ACCOUNT",
                    "src_id": m1.account_ref,
                    "rel_type": "RELATED_TO_ACCOUNT",
                    "dst_type": "ACCOUNT",
                    "dst_id": m2.account_ref,
                    "first_seen_ts": t0,
                    "last_seen_ts": t0 + timedelta(days=15),
                    "confidence": 0.85,
                    "provenance": "shared_device_cooccurrence",
                }
            )
        if rng.random() < 0.45:
            shared_mob = f"MOB_SHARED_M_{i // 2:04d}"
            t0 = start_ts + timedelta(days=int(rng.integers(0, 4)))
            for m in (m1, m2):
                rels.append(
                    {
                        "src_type": "ACCOUNT",
                        "src_id": m.account_ref,
                        "rel_type": "SHARED_MOBILE_IDENTIFIER",
                        "dst_type": "MOBILE_IDENTIFIER",
                        "dst_id": shared_mob,
                        "first_seen_ts": t0,
                        "last_seen_ts": t0 + timedelta(days=20),
                        "confidence": 0.88,
                        "provenance": "scamworld_mobile_pseudonym",
                    }
                )

    # Legitimate households / small businesses share devices, mobiles and get linked too, at the
    # same per-pair rates as mule rings, and there are far more of them: a shared entity or a
    # RELATED_TO edge is therefore weak evidence on its own (as in real bank data).
    n_house = min(len(legits) // 2, max(4, int(len(legits) * HOUSEHOLD_PAIR_FRACTION)))
    order = rng.permutation(len(legits))
    for h in range(n_house):
        l1, l2 = legits[int(order[2 * h])], legits[int(order[2 * h + 1])]
        t0 = start_ts + timedelta(days=int(rng.integers(-60, 5)))
        linked = False
        if rng.random() < 0.65:
            linked = True
            for acct in (l1, l2):
                rels.append(
                    {
                        "src_type": "ACCOUNT",
                        "src_id": acct.account_ref,
                        "rel_type": "USED_DEVICE",
                        "dst_type": "DEVICE",
                        "dst_id": f"DEV_FAMILY_{h:04d}",
                        "first_seen_ts": t0,
                        "last_seen_ts": start_ts + timedelta(days=30),
                        "confidence": 0.95,
                        "provenance": "household_shared_device",
                    }
                )
        if rng.random() < 0.45:
            linked = True
            for acct in (l1, l2):
                rels.append(
                    {
                        "src_type": "ACCOUNT",
                        "src_id": acct.account_ref,
                        "rel_type": "SHARED_MOBILE_IDENTIFIER",
                        "dst_type": "MOBILE_IDENTIFIER",
                        "dst_id": f"MOB_FAMILY_{h:04d}",
                        "first_seen_ts": t0,
                        "last_seen_ts": start_ts + timedelta(days=30),
                        "confidence": 0.9,
                        "provenance": "household_shared_mobile",
                    }
                )
        if linked:
            rels.append(
                {
                    "src_type": "ACCOUNT",
                    "src_id": l1.account_ref,
                    "rel_type": "RELATED_TO_ACCOUNT",
                    "dst_type": "ACCOUNT",
                    "dst_id": l2.account_ref,
                    "first_seen_ts": t0,
                    "last_seen_ts": start_ts + timedelta(days=30),
                    "confidence": 0.85,
                    "provenance": "household_cooccurrence",
                }
            )

    return rels
