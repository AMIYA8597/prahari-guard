"""Postgres SQLAlchemy Core implementation of ConsortiumRepository."""

from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, insert, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.uow import consortium_tx, tenant_tx
from prahari.core.ids import new_id
from prahari.core.timeutil import ensure_utc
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
from prahari.ports.consortium import (
    ConsortiumClusterDetail,
    ConsortiumClusterSummary,
    ConsortiumIdentifierView,
    ConsortiumLookupHit,
    ConsortiumSignalReceipt,
    ShareSignalCmd,
)


class PostgresConsortiumRepository:
    """SQLAlchemy Core repository for consortium signals, batch lookups, and DSU clusters."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def share_signal(self, cmd: ShareSignalCmd) -> ConsortiumSignalReceipt:
        at = ensure_utc(cmd.now)
        signal_id = new_id()
        async with consortium_tx(self._engine, cmd.actor.tenant_id) as conn:
            # Serialise signals for one identifier: the aggregate below is recomputed from
            # history, and two concurrent reports would otherwise each miss the other's row.
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(encode(:net_id, 'hex'), 0))"),
                {"net_id": cmd.net_id},
            )
            await conn.execute(
                insert(tables.consortium_signals).values(
                    id=signal_id,
                    reporting_tenant_id=cmd.actor.tenant_id,
                    net_id=cmd.net_id,
                    id_type=cmd.id_type.value,
                    signal=cmd.signal.value,
                    score=cmd.score,
                    evidence_ref=cmd.evidence_ref,
                    created_at=at,
                )
            )
            hist_rows = (
                await conn.execute(
                    select(
                        tables.consortium_signals.c.reporting_tenant_id,
                        tables.consortium_signals.c.signal,
                        tables.consortium_signals.c.score,
                        tables.consortium_signals.c.created_at,
                    ).where(tables.consortium_signals.c.net_id == cmd.net_id)
                )
            ).all()
            samples = [
                SignalSample(
                    reporting_tenant_id=r.reporting_tenant_id,
                    signal=ConsortiumSignal(r.signal),
                    score=Decimal(str(r.score)) if r.score is not None else None,
                    created_at=ensure_utc(r.created_at),
                )
                for r in hist_rows
            ]
            agg = aggregate_identifier_risk(samples)
            ident_row = (
                await conn.execute(
                    pg_insert(tables.consortium_identifiers)
                    .values(
                        net_id=cmd.net_id,
                        key_id=cmd.key_id,
                        id_type=cmd.id_type.value,
                        risk_level=agg.risk_level.value,
                        score=agg.score,
                        reporting_banks=agg.reporting_banks,
                        first_reported_at=at,
                        last_signal_at=at,
                        cluster_id=None,
                    )
                    .on_conflict_do_update(
                        index_elements=[tables.consortium_identifiers.c.net_id],
                        set_={
                            "key_id": cmd.key_id,
                            "risk_level": agg.risk_level.value,
                            "score": agg.score,
                            "reporting_banks": agg.reporting_banks,
                            "last_signal_at": at,
                        },
                    )
                    .returning(tables.consortium_identifiers)
                )
            ).one()

            for lk in cmd.links:
                a_id, b_id = lk.net_id_a, lk.net_id_b
                if lk.link_type is not ConsortiumLinkType.FUND_FLOW and a_id > b_id:
                    a_id, b_id = b_id, a_id
                await conn.execute(
                    pg_insert(tables.consortium_links)
                    .values(
                        net_id_a=a_id,
                        net_id_b=b_id,
                        link_type=lk.link_type.value,
                        weight=lk.weight,
                        first_seen=at,
                        last_seen=at,
                    )
                    .on_conflict_do_update(
                        index_elements=[
                            tables.consortium_links.c.net_id_a,
                            tables.consortium_links.c.net_id_b,
                            tables.consortium_links.c.link_type,
                        ],
                        set_={"weight": lk.weight, "last_seen": at},
                    )
                )

            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=cmd.actor.tenant_id,
                    topic="consortium.signal",
                    payload={"signal_id": str(signal_id), "net_id_hex": cmd.net_id.hex()},
                    occurred_at=at,
                    attempts=0,
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=cmd.actor.tenant_id,
                    occurred_at=at,
                    actor_type=cmd.actor.actor_type,
                    actor_id=cmd.actor.actor_id,
                    action="consortium.signal_shared",
                    entity_type="CONSORTIUM_SIGNAL",
                    entity_id=str(signal_id),
                    request_id=cmd.actor.request_id,
                    payload={"signal": cmd.signal.value, "risk_level": agg.risk_level.value},
                ),
            )
            return ConsortiumSignalReceipt(
                signal_id=signal_id,
                identifier=_row_to_ident(ident_row),
                created_at=at,
            )

    async def lookup_batch(
        self,
        *,
        tenant_id: UUID,
        net_ids: list[bytes],
    ) -> list[ConsortiumLookupHit]:
        validate_lookup_batch_size(len(net_ids))
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT net_id, risk_level, score, reporting_banks, cluster_id, "
                        "mobile_risk_level, revoked "
                        "FROM prahari.consortium_lookup(:net_ids)"
                    ),
                    {"net_ids": net_ids},
                )
            ).all()
            return [
                ConsortiumLookupHit(
                    net_id=bytes(r.net_id),
                    risk_level=ConsortiumRiskLevel(r.risk_level) if r.risk_level is not None else None,
                    score=Decimal(str(r.score)) if r.score is not None else None,
                    reporting_banks=int(r.reporting_banks) if r.reporting_banks is not None else None,
                    cluster_id=r.cluster_id,
                    mobile_risk_level=r.mobile_risk_level,
                    revoked=bool(r.revoked),
                )
                for r in rows
            ]

    async def recompute_clusters(self, *, now: datetime) -> list[ConsortiumClusterSummary]:
        at = ensure_utc(now)
        async with consortium_tx(self._engine) as conn:
            ident_rows = (
                await conn.execute(
                    select(
                        tables.consortium_identifiers.c.net_id,
                        tables.consortium_identifiers.c.risk_level,
                        tables.consortium_identifiers.c.cluster_id,
                    )
                )
            ).all()
            link_rows = (
                await conn.execute(
                    select(
                        tables.consortium_links.c.net_id_a,
                        tables.consortium_links.c.net_id_b,
                        tables.consortium_links.c.link_type,
                        tables.consortium_links.c.weight,
                    )
                )
            ).all()

            node_risks = {bytes(r.net_id): ConsortiumRiskLevel(r.risk_level) for r in ident_rows}
            existing_clusters = {bytes(r.net_id): r.cluster_id for r in ident_rows}
            edges = [
                LinkEdge(
                    net_id_a=bytes(r.net_id_a),
                    net_id_b=bytes(r.net_id_b),
                    link_type=ConsortiumLinkType(r.link_type),
                    weight=Decimal(str(r.weight)),
                )
                for r in link_rows
            ]

            node_to_cluster, summaries = await asyncio.to_thread(
                compute_clusters,
                edges,
                node_risks=node_risks,
                existing_clusters=existing_clusters,
                new_id_fn=new_id,
            )

            await conn.execute(
                update(tables.consortium_clusters).values(size=0, confirmed_count=0, computed_at=at)
            )
            if summaries:
                stmt = pg_insert(tables.consortium_clusters).values(
                    [
                        {
                            "cluster_id": s.cluster_id,
                            "size": s.size,
                            "confirmed_count": s.confirmed_count,
                            "risk_level": s.risk_level.value,
                            "computed_at": at,
                        }
                        for s in summaries
                    ]
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=[tables.consortium_clusters.c.cluster_id],
                    set_={
                        "size": stmt.excluded.size,
                        "confirmed_count": stmt.excluded.confirmed_count,
                        "risk_level": stmt.excluded.risk_level,
                        "computed_at": stmt.excluded.computed_at,
                    },
                )
                await conn.execute(stmt)
            for nid, cid in node_to_cluster.items():
                await conn.execute(
                    update(tables.consortium_identifiers)
                    .where(tables.consortium_identifiers.c.net_id == nid)
                    .values(cluster_id=cid)
                )

            return [
                ConsortiumClusterSummary(
                    cluster_id=s.cluster_id,
                    size=s.size,
                    confirmed_count=s.confirmed_count,
                    risk_level=s.risk_level,
                    computed_at=at,
                )
                for s in summaries
            ]

    async def list_clusters(
        self,
        *,
        risk_level: ClusterRiskLevel | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[ConsortiumClusterSummary]:
        async with consortium_tx(self._engine) as conn:
            conds: list[Any] = [tables.consortium_clusters.c.size > 0]
            if risk_level is not None:
                conds.append(tables.consortium_clusters.c.risk_level == risk_level.value)
            if after is not None:
                after_ts, after_id = after
                conds.append(
                    or_(
                        tables.consortium_clusters.c.computed_at < after_ts,
                        and_(
                            tables.consortium_clusters.c.computed_at == after_ts,
                            tuple_(tables.consortium_clusters.c.cluster_id) < tuple_(after_id),
                        ),
                    )
                )
            stmt = select(tables.consortium_clusters)
            if conds:
                stmt = stmt.where(and_(*conds))
            stmt = stmt.order_by(
                tables.consortium_clusters.c.computed_at.desc(),
                tables.consortium_clusters.c.cluster_id.desc(),
            ).limit(limit)
            rows = (await conn.execute(stmt)).all()
            return [_row_to_cluster(r) for r in rows]

    async def get_cluster(self, *, cluster_id: UUID) -> ConsortiumClusterDetail | None:
        async with consortium_tx(self._engine) as conn:
            row = (
                await conn.execute(
                    select(tables.consortium_clusters).where(
                        tables.consortium_clusters.c.cluster_id == cluster_id,
                        tables.consortium_clusters.c.size > 0,
                    )
                )
            ).first()
            if row is None:
                return None
            member_rows = (
                await conn.execute(
                    select(tables.consortium_identifiers).where(
                        tables.consortium_identifiers.c.cluster_id == cluster_id
                    )
                )
            ).all()
            return ConsortiumClusterDetail(
                summary=_row_to_cluster(row),
                members=tuple(_row_to_ident(m) for m in member_rows),
            )


def _row_to_ident(r: Any) -> ConsortiumIdentifierView:
    return ConsortiumIdentifierView(
        net_id=bytes(r.net_id),
        key_id=str(r.key_id),
        id_type=IdentifierType(r.id_type),
        risk_level=ConsortiumRiskLevel(r.risk_level),
        score=Decimal(str(r.score)),
        reporting_banks=int(r.reporting_banks),
        first_reported_at=ensure_utc(r.first_reported_at),
        last_signal_at=ensure_utc(r.last_signal_at),
        cluster_id=r.cluster_id,
    )


def _row_to_cluster(r: Any) -> ConsortiumClusterSummary:
    return ConsortiumClusterSummary(
        cluster_id=r.cluster_id,
        size=int(r.size),
        confirmed_count=int(r.confirmed_count),
        risk_level=ClusterRiskLevel(r.risk_level),
        computed_at=ensure_utc(r.computed_at),
    )
