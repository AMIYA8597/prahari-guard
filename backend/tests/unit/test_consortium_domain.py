"""Unit tests for consortium identifier normalisation, risk decay, and DSU clustering."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from prahari.core.crypto import ConsortiumHasher, InvalidIdentifierError
from prahari.core.errors import ValidationError
from prahari.domain.consortium import (
    LinkEdge,
    SignalSample,
    aggregate_identifier_risk,
    compute_clusters,
    validate_lookup_batch_size,
)
from prahari.domain.enums import (
    ClusterRiskLevel,
    ConsortiumLinkType,
    ConsortiumRiskLevel,
    ConsortiumSignal,
    IdentifierType,
)


def test_normalisation_and_consortium_hasher_equivalences_t_con_01() -> None:
    """T-CON-01: Phone, VPA, and IFSC:account variants hash to identical keyed net_ids."""
    hasher = ConsortiumHasher(
        keys={"c1": b"\x11" * 32, "c2": b"\x22" * 32},
        active_kid="c1",
    )
    variants = ["+91 98765-43210", "09876543210", "919876543210", "9876543210"]
    digests = {hasher.net_id(IdentifierType.MOBILE, v) for v in variants}
    assert len(digests) == 1
    assert hasher.net_id(IdentifierType.VPA, "  Mule.One@OKAxis ") == hasher.net_id(
        IdentifierType.VPA, "mule.one@okaxis"
    )
    assert hasher.net_id(IdentifierType.ACCOUNT, "prba0001234:1234 5678") == hasher.net_id(
        IdentifierType.ACCOUNT, "PRBA0001234:12345678"
    )
    assert hasher.net_id(IdentifierType.MOBILE, "9876543210", kid="c2")[0] == "c2"

    with pytest.raises(InvalidIdentifierError):
        hasher.net_id(IdentifierType.MOBILE, "12345")


def test_released_genuine_lowers_identifier_risk_t_con_03() -> None:
    """T-CON-03: RELEASED_GENUINE strictly reduces identifier risk score and tier."""
    t0 = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    b1, b2 = uuid4(), uuid4()

    empty_agg = aggregate_identifier_risk([])
    assert empty_agg.risk_level is ConsortiumRiskLevel.WATCH
    assert empty_agg.reporting_banks == 0

    s_conf = SignalSample(b1, ConsortiumSignal.MULE_CONFIRMED, None, t0)
    agg_conf = aggregate_identifier_risk([s_conf])
    assert agg_conf.risk_level is ConsortiumRiskLevel.CONFIRMED_MULE
    assert agg_conf.score == Decimal("0.8500")
    assert agg_conf.reporting_banks == 1

    s_rel = SignalSample(b2, ConsortiumSignal.RELEASED_GENUINE, None, t0 + timedelta(hours=2))
    agg_after_rel = aggregate_identifier_risk([s_conf, s_rel])
    assert agg_after_rel.score < agg_conf.score
    assert agg_after_rel.risk_level is ConsortiumRiskLevel.SUSPECT
    assert agg_after_rel.reporting_banks == 2

    s_rel2 = SignalSample(b1, ConsortiumSignal.RELEASED_GENUINE, None, t0 + timedelta(hours=4))
    agg_cleared = aggregate_identifier_risk([s_conf, s_rel, s_rel2])
    assert agg_cleared.score == Decimal("0.0000")
    assert agg_cleared.risk_level is ConsortiumRiskLevel.CLEARED


def test_compute_clusters_thresholds_risk_and_stable_ids() -> None:
    """Verify S9.12 edge weight cutoff, cluster risk classification, and majority ID reuse."""
    n1, n2, n3, n4 = b"\x01" * 32, b"\x02" * 32, b"\x03" * 32, b"\x04" * 32
    old_cid = uuid4()
    edges = [
        LinkEdge(n1, n2, ConsortiumLinkType.SHARED_DEVICE, Decimal("1.0")),
        LinkEdge(n2, n3, ConsortiumLinkType.FUND_FLOW, Decimal("1.5")),
        LinkEdge(n3, n4, ConsortiumLinkType.FUND_FLOW, Decimal("0.2")),  # below 1.0 threshold -> excluded
    ]
    node_risks = {
        n1: ConsortiumRiskLevel.CONFIRMED_MULE,
        n2: ConsortiumRiskLevel.CONFIRMED_MULE,
        n3: ConsortiumRiskLevel.SUSPECT,
        n4: ConsortiumRiskLevel.WATCH,
    }
    node_to_cid, clusters = compute_clusters(
        edges,
        node_risks=node_risks,
        existing_clusters={n1: old_cid, n2: old_cid, n3: None, n4: None},
        new_id_fn=uuid4,
    )
    assert node_to_cid[n1] == old_cid
    assert node_to_cid[n2] == old_cid
    assert node_to_cid[n3] == old_cid
    assert node_to_cid[n4] != old_cid

    by_id = {c.cluster_id: c for c in clusters}
    assert by_id[old_cid].risk_level is ClusterRiskLevel.CONFIRMED_MULE
    assert by_id[old_cid].size == 3
    assert by_id[node_to_cid[n4]].risk_level is ClusterRiskLevel.WATCH


def test_lookup_batch_cap_t_con_04() -> None:
    """T-CON-04: Batch lookup accepts up to 500 ids and rejects 0 or 501."""
    validate_lookup_batch_size(1)
    validate_lookup_batch_size(500)
    with pytest.raises(ValidationError):
        validate_lookup_batch_size(0)
    with pytest.raises(ValidationError):
        validate_lookup_batch_size(501)


def test_one_bank_repeating_a_signal_counts_once_with_its_latest_opinion() -> None:
    """P2 item 20: repeated reports from a single bank cannot escalate an identifier alone."""
    t0 = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    b1, b2 = uuid4(), uuid4()
    spam = [
        SignalSample(b1, ConsortiumSignal.MULE_SUSPECT, None, t0 + timedelta(minutes=i)) for i in range(5)
    ]
    agg = aggregate_identifier_risk(spam)
    assert agg.score == Decimal("0.4500")
    assert agg.risk_level is ConsortiumRiskLevel.SUSPECT
    assert agg.reporting_banks == 1

    # Two independent banks do corroborate each other.
    both = aggregate_identifier_risk([*spam, SignalSample(b2, ConsortiumSignal.MULE_SUSPECT, None, t0)])
    assert both.score == Decimal("0.9000")
    assert both.risk_level is ConsortiumRiskLevel.CONFIRMED_MULE

    # A bank that later releases the account as genuine replaces its earlier suspicion.
    retracted = aggregate_identifier_risk(
        [*spam, SignalSample(b1, ConsortiumSignal.RELEASED_GENUINE, None, t0 + timedelta(hours=1))]
    )
    assert retracted.score == Decimal("0.0000")
    assert retracted.risk_level is ConsortiumRiskLevel.CLEARED
