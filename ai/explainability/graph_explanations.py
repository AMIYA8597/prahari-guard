"""Deterministic analyst-facing graph neighbourhood evidence extractor."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from ai.schemas.explanation_schema import GraphEvidenceItem


def extract_graph_evidence_for_account(
    *,
    account_ref: str,
    txns_df: pd.DataFrame,
    rels_df: pd.DataFrame,
    cutoff_ts: datetime,
    model_version: str = "mule-hybrid-v1",
    graph_snapshot_version: str = "hetero-graph-v1",
    max_refs: int = 10,
) -> list[GraphEvidenceItem]:
    """Extract verifiable 1-2 hop graph evidence items strictly at or before cutoff_ts."""
    ts_c = pd.Timestamp(cutoff_ts)
    cutoff = pd.Timestamp(cutoff_ts, tz="UTC") if ts_c.tz is None else ts_c
    w24 = cutoff - timedelta(hours=24)

    elig_txns = txns_df[txns_df["event_ts"] <= cutoff]
    elig_rels = rels_df[rels_df["first_seen_ts"] <= cutoff]
    evidence: list[GraphEvidenceItem] = []

    # 1. Elevated incoming counterparty diversity (24h)
    in_24h = elig_txns[(elig_txns["payee_account_ref"] == account_ref) & (elig_txns["event_ts"] >= w24)]
    unique_senders = in_24h["payer_account_ref"].astype(str).unique().tolist()
    if len(unique_senders) >= 4:
        evidence.append(
            GraphEvidenceItem(
                explanation_code="ELEVATED_INCOMING_COUNTERPARTY_DIVERSITY",
                summary=(
                    f"Account received transfers from {len(unique_senders)} distinct senders "
                    "within the 24h window prior to cutoff."
                ),
                supporting_account_refs=unique_senders[:max_refs],
                supporting_txn_refs=in_24h["txn_id"].astype(str).tolist()[:max_refs],
                relationship_type="TRANSFERRED_TO",
                time_window=f"{w24.isoformat()}..{cutoff.isoformat()}",
                model_version=model_version,
                graph_snapshot_version=graph_snapshot_version,
                confidence_limitation=(
                    "High fan-in also occurs in legitimate kirana/merchant accounts; verify business profile."
                ),
            )
        )

    # 2. Cross-institution flow & rapid pass-through
    out_24h = elig_txns[(elig_txns["payer_account_ref"] == account_ref) & (elig_txns["event_ts"] >= w24)]
    if not in_24h.empty and not out_24h.empty:
        in_insts = set(in_24h["payer_institution"].astype(str))
        out_insts = set(out_24h["payee_institution"].astype(str))
        if len(in_insts | out_insts) >= 2:
            evidence.append(
                GraphEvidenceItem(
                    explanation_code="CROSS_INSTITUTION_FLOW",
                    summary=(
                        f"Incoming and outgoing transfers span {len(in_insts | out_insts)} "
                        "distinct simulated institutions in 24h."
                    ),
                    supporting_account_refs=(
                        in_24h["payer_account_ref"].astype(str).tolist()[:4]
                        + out_24h["payee_account_ref"].astype(str).tolist()[:4]
                    ),
                    supporting_txn_refs=(
                        in_24h["txn_id"].astype(str).tolist()[:4] + out_24h["txn_id"].astype(str).tolist()[:4]
                    ),
                    relationship_type="TRANSFERRED_TO",
                    time_window=f"{w24.isoformat()}..{cutoff.isoformat()}",
                    model_version=model_version,
                    graph_snapshot_version=graph_snapshot_version,
                    confidence_limitation=(
                        "Cross-institution flow is an investigative indicator, not proof of laundering."
                    ),
                )
            )

    # 3. Shared device co-occurrence
    my_devs = set(
        elig_rels[(elig_rels["src_id"] == account_ref) & (elig_rels["rel_type"] == "USED_DEVICE")][
            "dst_id"
        ].astype(str)
    )
    co_dev_accts = sorted(
        set(
            elig_rels[
                (elig_rels["rel_type"] == "USED_DEVICE") & (elig_rels["dst_id"].astype(str).isin(my_devs))
            ]["src_id"].astype(str)
        )
        - {account_ref}
    )
    if co_dev_accts:
        evidence.append(
            GraphEvidenceItem(
                explanation_code="SHARED_DEVICE_RELATIONSHIP",
                summary=f"Account shares a device fingerprint with {len(co_dev_accts)} other account(s).",
                supporting_account_refs=co_dev_accts[:max_refs],
                supporting_txn_refs=[],
                relationship_type="USED_DEVICE",
                time_window=f"..{cutoff.isoformat()}",
                model_version=model_version,
                graph_snapshot_version=graph_snapshot_version,
                confidence_limitation=(
                    "A shared device relationship does NOT prove common human ownership or control; "
                    "family or shared business terminals must be ruled out."
                ),
            )
        )

    # 4. Shared pseudonymous mobile relationship
    my_mobs = set(
        elig_rels[
            (elig_rels["src_id"] == account_ref) & (elig_rels["rel_type"] == "SHARED_MOBILE_IDENTIFIER")
        ]["dst_id"].astype(str)
    )
    co_mob_accts = sorted(
        set(
            elig_rels[
                (elig_rels["rel_type"] == "SHARED_MOBILE_IDENTIFIER")
                & (elig_rels["dst_id"].astype(str).isin(my_mobs))
            ]["src_id"].astype(str)
        )
        - {account_ref}
    )
    if co_mob_accts:
        evidence.append(
            GraphEvidenceItem(
                explanation_code="SHARED_MOBILE_RELATIONSHIP",
                summary=(
                    f"Account shares a pseudonymous mobile identifier with "
                    f"{len(co_mob_accts)} other account(s)."
                ),
                supporting_account_refs=co_mob_accts[:max_refs],
                supporting_txn_refs=[],
                relationship_type="SHARED_MOBILE_IDENTIFIER",
                time_window=f"..{cutoff.isoformat()}",
                model_version=model_version,
                graph_snapshot_version=graph_snapshot_version,
                confidence_limitation=(
                    "Shared mobile identifier is a correlation signal requiring verification, "
                    "not conclusive proof."
                ),
            )
        )

    return evidence
