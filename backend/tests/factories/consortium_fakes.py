"""In-memory ConsortiumRepository fake for Phase B11 unit and API tests."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from prahari.core.ids import new_id
from prahari.domain.consortium import (
    LinkEdge,
    SignalSample,
    aggregate_identifier_risk,
    compute_clusters,
    validate_lookup_batch_size,
)
from prahari.domain.enums import ClusterRiskLevel, ConsortiumLinkType, ConsortiumRiskLevel
from prahari.ports.consortium import (
    ConsortiumClusterDetail,
    ConsortiumClusterSummary,
    ConsortiumIdentifierView,
    ConsortiumLookupHit,
    ConsortiumSignalReceipt,
    ShareSignalCmd,
)


class InMemoryConsortiumRepository:
    """In-memory fake implementing `ConsortiumRepository` without Postgres."""

    def __init__(self) -> None:
        self.signals_by_net_id: dict[bytes, list[SignalSample]] = {}
        self.identifiers: dict[bytes, ConsortiumIdentifierView] = {}
        self.links: dict[tuple[bytes, bytes, ConsortiumLinkType], LinkEdge] = {}
        self.clusters: dict[UUID, ConsortiumClusterSummary] = {}
        self.mobile_risk: dict[bytes, tuple[str, bool]] = {}

    async def share_signal(self, cmd: ShareSignalCmd) -> ConsortiumSignalReceipt:
        sig_id = new_id()
        sample = SignalSample(
            reporting_tenant_id=cmd.actor.tenant_id,
            signal=cmd.signal,
            score=cmd.score,
            created_at=cmd.now,
        )
        history = self.signals_by_net_id.setdefault(cmd.net_id, [])
        history.append(sample)
        agg = aggregate_identifier_risk(history)
        prev = self.identifiers.get(cmd.net_id)
        ident = ConsortiumIdentifierView(
            net_id=cmd.net_id,
            key_id=cmd.key_id,
            id_type=cmd.id_type,
            risk_level=agg.risk_level,
            score=agg.score,
            reporting_banks=agg.reporting_banks,
            first_reported_at=prev.first_reported_at if prev else cmd.now,
            last_signal_at=cmd.now,
            cluster_id=prev.cluster_id if prev else None,
        )
        self.identifiers[cmd.net_id] = ident
        for lk in cmd.links:
            a, b = lk.net_id_a, lk.net_id_b
            if lk.link_type is not ConsortiumLinkType.FUND_FLOW and a > b:
                a, b = b, a
            self.links[(a, b, lk.link_type)] = LinkEdge(
                net_id_a=a,
                net_id_b=b,
                link_type=lk.link_type,
                weight=lk.weight,
            )
        return ConsortiumSignalReceipt(signal_id=sig_id, identifier=ident, created_at=cmd.now)

    async def lookup_batch(
        self,
        *,
        tenant_id: UUID,
        net_ids: list[bytes],
    ) -> list[ConsortiumLookupHit]:
        _ = tenant_id
        validate_lookup_batch_size(len(net_ids))
        hits: list[ConsortiumLookupHit] = []
        for nid in net_ids:
            ident = self.identifiers.get(nid)
            mob_level, revoked = self.mobile_risk.get(nid, (None, False))
            hits.append(
                ConsortiumLookupHit(
                    net_id=nid,
                    risk_level=ident.risk_level if ident else None,
                    score=ident.score if ident else None,
                    reporting_banks=ident.reporting_banks if ident else None,
                    cluster_id=ident.cluster_id if ident else None,
                    mobile_risk_level=mob_level,
                    revoked=revoked,
                )
            )
        return hits

    async def recompute_clusters(self, *, now: datetime) -> list[ConsortiumClusterSummary]:
        node_risks: dict[bytes, ConsortiumRiskLevel] = {
            nid: v.risk_level for nid, v in self.identifiers.items()
        }
        existing: dict[bytes, UUID | None] = {nid: v.cluster_id for nid, v in self.identifiers.items()}
        node_to_cluster, computed = compute_clusters(
            list(self.links.values()),
            node_risks=node_risks,
            existing_clusters=existing,
            new_id_fn=new_id,
        )
        self.clusters = {}
        out: list[ConsortiumClusterSummary] = []
        for item in computed:
            row = ConsortiumClusterSummary(
                cluster_id=item.cluster_id,
                size=item.size,
                confirmed_count=item.confirmed_count,
                risk_level=item.risk_level,
                computed_at=now,
            )
            self.clusters[row.cluster_id] = row
            out.append(row)
        for nid, cid in node_to_cluster.items():
            cur = self.identifiers[nid]
            self.identifiers[nid] = ConsortiumIdentifierView(
                net_id=cur.net_id,
                key_id=cur.key_id,
                id_type=cur.id_type,
                risk_level=cur.risk_level,
                score=cur.score,
                reporting_banks=cur.reporting_banks,
                first_reported_at=cur.first_reported_at,
                last_signal_at=cur.last_signal_at,
                cluster_id=cid,
            )
        return out

    async def list_clusters(
        self,
        *,
        risk_level: ClusterRiskLevel | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[ConsortiumClusterSummary]:
        rows = list(self.clusters.values())
        if risk_level is not None:
            rows = [r for r in rows if r.risk_level is risk_level]
        rows.sort(key=lambda r: (r.computed_at, str(r.cluster_id)), reverse=True)
        if after is not None:
            after_ts, after_id = after
            rows = [
                r
                for r in rows
                if (r.computed_at < after_ts) or (r.computed_at == after_ts and r.cluster_id < after_id)
            ]
        return rows[:limit]

    async def get_cluster(self, *, cluster_id: UUID) -> ConsortiumClusterDetail | None:
        summary = self.clusters.get(cluster_id)
        if summary is None:
            return None
        members = tuple(v for v in self.identifiers.values() if v.cluster_id == cluster_id)
        return ConsortiumClusterDetail(summary=summary, members=members)
