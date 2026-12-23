"""Postgres SQLAlchemy Core repository for mule profiles, alerts, and investigation cases."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import insert, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.case_note_crypto import encrypt_note_body, read_note_body
from prahari.adapters.db.uow import tenant_tx
from prahari.core.crypto import AesGcmKeyring
from prahari.core.errors import ConflictError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.pagination import Page, decode_cursor, encode_cursor
from prahari.domain.cases import (
    TERMINAL_CASE_STATUSES,
    alert_dedupe_key,
    case_sla_due,
    classify_mule_alert_severity,
    ensure_case_open,
    severity_to_priority,
    validate_case_closure_status,
)
from prahari.domain.enums import (
    ActorType,
    AlertKind,
    AlertSeverity,
    AlertStatus,
    CaseKind,
    CaseStatus,
    StrReportStatus,
)
from prahari.domain.features.schema import MuleFeatureVector
from prahari.ports.cases import (
    AccountDirectoryRecord,
    AlertRecord,
    CaseActor,
    CaseEventRecord,
    CaseNoteRecord,
    CaseRecord,
    CloseCaseCmd,
    CreateCaseCmd,
    MuleProfileRecord,
    UpsertMuleEvalCmd,
)

_TERMINAL_VALUES: tuple[str, ...] = tuple(s.value for s in TERMINAL_CASE_STATUSES)


def _row_to_alert(row: Any) -> AlertRecord:
    return AlertRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        kind=AlertKind(row.kind),
        severity=AlertSeverity(row.severity),
        subject_account_id=row.subject_account_id,
        decision_id=row.decision_id,
        score=float(row.score) if row.score is not None else None,
        reason_codes=tuple(row.reason_codes or ()),
        dedupe_key=str(row.dedupe_key),
        status=AlertStatus(row.status),
        case_id=row.case_id,
        created_at=row.created_at,
    )


def _row_to_case(row: Any) -> CaseRecord:
    return CaseRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        case_number=str(row.case_number),
        kind=CaseKind(row.kind),
        status=CaseStatus(row.status),
        priority=int(row.priority),
        assignee_user_id=row.assignee_user_id,
        subject_account_id=row.subject_account_id,
        opened_at=row.opened_at,
        sla_due_at=row.sla_due_at,
        closed_at=row.closed_at,
        closure_reason=row.closure_reason,
        version=int(row.version),
    )


async def _next_case_number(conn: AsyncConnection, tenant_id: UUID) -> str:
    stmt = (
        pg_insert(tables.tenant_counters)
        .values(tenant_id=tenant_id, name="case_seq", value=1)
        .on_conflict_do_update(
            index_elements=[tables.tenant_counters.c.tenant_id, tables.tenant_counters.c.name],
            set_={"value": tables.tenant_counters.c.value + 1},
        )
        .returning(tables.tenant_counters.c.value)
    )
    seq = int((await conn.execute(stmt)).scalar_one())
    return f"CASE-{seq:06d}"


class PostgresCasesRepository:
    """Tenant-scoped SQLAlchemy Core repository implementing `CasesRepository`."""

    def __init__(self, engine: AsyncEngine, cursor_signing_key: bytes, *, keyring: AesGcmKeyring) -> None:
        self._engine = engine
        self._cursor_key = cursor_signing_key
        # Case-note bodies are encrypted at rest (R13); there is deliberately no plaintext path.
        self._keyring = keyring

    async def upsert_mule_evaluation(self, cmd: UpsertMuleEvalCmd) -> MuleProfileRecord:
        vec = cmd.features
        sc = cmd.score_result
        sev = classify_mule_alert_severity(sc.score)

        async with tenant_tx(self._engine, cmd.tenant_id) as conn:
            feat_stmt = (
                pg_insert(tables.mule_features)
                .values(
                    tenant_id=cmd.tenant_id,
                    account_id=cmd.account_id,
                    as_of=cmd.evaluated_at,
                    account_age_days=vec.account_age_days,
                    credits_24h_count=vec.credits_24h_count,
                    credits_24h_paise=vec.credits_24h_paise,
                    distinct_payers_24h=vec.distinct_payers_24h,
                    distinct_payer_banks_24h=vec.distinct_payer_banks_24h,
                    pass_through_ratio_1h=vec.pass_through_ratio_1h,
                    median_dwell_minutes=vec.median_dwell_minutes,
                    credits_30d_paise=vec.credits_30d_paise,
                    declared_ratio_30d=vec.declared_ratio_30d,
                    dormant_reactivated=vec.dormant_reactivated,
                    new_device_before_burst=vec.new_device_before_burst,
                )
                .on_conflict_do_update(
                    index_elements=[tables.mule_features.c.tenant_id, tables.mule_features.c.account_id],
                    set_={
                        "as_of": cmd.evaluated_at,
                        "account_age_days": vec.account_age_days,
                        "credits_24h_count": vec.credits_24h_count,
                        "credits_24h_paise": vec.credits_24h_paise,
                        "distinct_payers_24h": vec.distinct_payers_24h,
                        "distinct_payer_banks_24h": vec.distinct_payer_banks_24h,
                        "pass_through_ratio_1h": vec.pass_through_ratio_1h,
                        "median_dwell_minutes": vec.median_dwell_minutes,
                        "credits_30d_paise": vec.credits_30d_paise,
                        "declared_ratio_30d": vec.declared_ratio_30d,
                        "dormant_reactivated": vec.dormant_reactivated,
                        "new_device_before_burst": vec.new_device_before_burst,
                    },
                )
            )
            await conn.execute(feat_stmt)

            score_stmt = (
                pg_insert(tables.mule_scores)
                .values(
                    tenant_id=cmd.tenant_id,
                    account_id=cmd.account_id,
                    score=round(sc.score, 4),
                    model=sc.model_label,
                    top_reasons=list(sc.top_reasons),
                    computed_at=cmd.evaluated_at,
                )
                .on_conflict_do_update(
                    index_elements=[tables.mule_scores.c.tenant_id, tables.mule_scores.c.account_id],
                    set_={
                        "score": round(sc.score, 4),
                        "model": sc.model_label,
                        "top_reasons": list(sc.top_reasons),
                        "computed_at": cmd.evaluated_at,
                    },
                )
            )
            await conn.execute(score_stmt)

            if sev is not None:
                await self._upsert_alert_and_link_case(conn, cmd, sev)

        return MuleProfileRecord(
            tenant_id=cmd.tenant_id,
            account_id=cmd.account_id,
            as_of=cmd.evaluated_at,
            features=vec,
            score=round(sc.score, 4),
            model=sc.model_label,
            top_reasons=sc.top_reasons,
        )

    async def _upsert_alert_and_link_case(
        self,
        conn: Any,
        cmd: UpsertMuleEvalCmd,
        severity: AlertSeverity,
    ) -> None:
        sc = cmd.score_result
        dedupe_key = alert_dedupe_key(
            kind=AlertKind.PAYEE_MULE_RISK,
            subject_id=cmd.account_id,
            at=cmd.evaluated_at,
        )
        open_case = (
            await conn.execute(
                select(tables.cases.c.id)
                .where(
                    tables.cases.c.tenant_id == cmd.tenant_id,
                    tables.cases.c.subject_account_id == cmd.account_id,
                    tables.cases.c.status.notin_(_TERMINAL_VALUES),
                )
                .order_by(tables.cases.c.opened_at.desc())
                .limit(1)
            )
        ).first()

        case_id: UUID
        created_case = False
        if open_case is not None:
            case_id = open_case.id
        else:
            case_id = new_id()
            created_case = True
            prio = severity_to_priority(severity)
            case_num = await _next_case_number(conn, cmd.tenant_id)
            await conn.execute(
                insert(tables.cases).values(
                    id=case_id,
                    tenant_id=cmd.tenant_id,
                    case_number=case_num,
                    kind=CaseKind.MULE_SUSPECT.value,
                    status=CaseStatus.NEW.value,
                    priority=prio,
                    assignee_user_id=None,
                    subject_account_id=cmd.account_id,
                    opened_at=cmd.evaluated_at,
                    sla_due_at=case_sla_due(priority=prio, opened_at=cmd.evaluated_at),
                    closed_at=None,
                    closure_reason=None,
                    version=1,
                )
            )
            await conn.execute(
                insert(tables.case_events).values(
                    id=new_id(),
                    tenant_id=cmd.tenant_id,
                    case_id=case_id,
                    event="case.opened",
                    actor_type=ActorType.SYSTEM.value,
                    actor_id="mule-monitor",
                    at=cmd.evaluated_at,
                    details={"severity": severity.value, "score": round(sc.score, 4)},
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=cmd.tenant_id,
                    occurred_at=cmd.evaluated_at,
                    actor_type=ActorType.SYSTEM,
                    actor_id="mule-monitor",
                    action="case.opened",
                    entity_type="CASE",
                    entity_id=str(case_id),
                    request_id=None,
                    payload={"severity": severity.value, "score": round(sc.score, 4), "auto": True},
                ),
            )

        alert_id = new_id()
        alert_stmt = (
            pg_insert(tables.alerts)
            .values(
                id=alert_id,
                tenant_id=cmd.tenant_id,
                kind=AlertKind.PAYEE_MULE_RISK.value,
                severity=severity.value,
                subject_account_id=cmd.account_id,
                decision_id=None,
                score=round(sc.score, 4),
                reason_codes=list(sc.top_reasons),
                dedupe_key=dedupe_key,
                status=AlertStatus.LINKED.value,
                case_id=case_id,
                created_at=cmd.evaluated_at,
            )
            .on_conflict_do_update(
                index_elements=[tables.alerts.c.tenant_id, tables.alerts.c.dedupe_key],
                set_={
                    "severity": severity.value,
                    "score": round(sc.score, 4),
                    "reason_codes": list(sc.top_reasons),
                    "case_id": case_id,
                },
            )
        )
        await conn.execute(alert_stmt)
        if created_case:
            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=cmd.tenant_id,
                    topic="alert.raised",
                    payload={"alert_id": str(alert_id), "case_id": str(case_id)},
                    occurred_at=cmd.evaluated_at,
                    published_at=None,
                    attempts=0,
                )
            )

    async def get_mule_profile(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
    ) -> MuleProfileRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            f_row = (
                await conn.execute(
                    select(tables.mule_features).where(
                        tables.mule_features.c.tenant_id == tenant_id,
                        tables.mule_features.c.account_id == account_id,
                    )
                )
            ).first()
            s_row = (
                await conn.execute(
                    select(tables.mule_scores).where(
                        tables.mule_scores.c.tenant_id == tenant_id,
                        tables.mule_scores.c.account_id == account_id,
                    )
                )
            ).first()
            if f_row is None or s_row is None:
                return None

            vec = MuleFeatureVector(
                account_age_days=int(f_row.account_age_days),
                credits_24h_count=int(f_row.credits_24h_count),
                credits_24h_paise=int(f_row.credits_24h_paise),
                distinct_payers_24h=int(f_row.distinct_payers_24h),
                distinct_payer_banks_24h=int(f_row.distinct_payer_banks_24h),
                pass_through_ratio_1h=(
                    float(f_row.pass_through_ratio_1h) if f_row.pass_through_ratio_1h is not None else None
                ),
                median_dwell_minutes=(
                    float(f_row.median_dwell_minutes) if f_row.median_dwell_minutes is not None else None
                ),
                credits_30d_paise=int(f_row.credits_30d_paise),
                declared_ratio_30d=(
                    float(f_row.declared_ratio_30d) if f_row.declared_ratio_30d is not None else None
                ),
                dormant_reactivated=bool(f_row.dormant_reactivated),
                new_device_before_burst=bool(f_row.new_device_before_burst),
            )
            return MuleProfileRecord(
                tenant_id=tenant_id,
                account_id=account_id,
                as_of=f_row.as_of,
                features=vec,
                score=float(s_row.score),
                model=str(s_row.model),
                top_reasons=tuple(s_row.top_reasons or ()),
            )

    async def list_alerts(
        self,
        *,
        tenant_id: UUID,
        status: AlertStatus | None,
        limit: int,
        cursor: str | None,
    ) -> Page[AlertRecord]:
        stmt = select(tables.alerts).where(tables.alerts.c.tenant_id == tenant_id)
        if status is not None:
            stmt = stmt.where(tables.alerts.c.status == status.value)
        if cursor is not None:
            pos_t, pos_id = decode_cursor(cursor, self._cursor_key)
            stmt = stmt.where(tuple_(tables.alerts.c.created_at, tables.alerts.c.id) < tuple_(pos_t, pos_id))
        stmt = stmt.order_by(tables.alerts.c.created_at.desc(), tables.alerts.c.id.desc()).limit(limit + 1)
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = list((await conn.execute(stmt)).all())
        has_more = len(rows) > limit
        items = [_row_to_alert(r) for r in rows[:limit]]
        nxt = (
            encode_cursor(items[-1].created_at, items[-1].id, self._cursor_key)
            if has_more and items
            else None
        )
        return Page(items=items, next_cursor=nxt, has_more=has_more)

    async def dismiss_alert(
        self,
        *,
        actor: CaseActor,
        alert_id: UUID,
        reason: str,
        at: datetime,
    ) -> AlertRecord:
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            row = (
                await conn.execute(
                    update(tables.alerts)
                    .where(
                        tables.alerts.c.tenant_id == actor.tenant_id,
                        tables.alerts.c.id == alert_id,
                    )
                    .values(status=AlertStatus.DISMISSED.value)
                    .returning(tables.alerts)
                )
            ).first()
            if row is None:
                msg = "Alert not found"
                raise NotFoundError(msg)
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="alert.dismissed",
                    entity_type="ALERT",
                    entity_id=str(alert_id),
                    request_id=actor.request_id,
                    payload={"reason": reason},
                ),
            )
            return _row_to_alert(row)

    async def get_alert(self, *, tenant_id: UUID, alert_id: UUID) -> AlertRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.alerts).where(
                        tables.alerts.c.tenant_id == tenant_id,
                        tables.alerts.c.id == alert_id,
                    )
                )
            ).first()
        return _row_to_alert(row) if row is not None else None

    async def list_accounts(
        self,
        *,
        tenant_id: UUID,
        limit: int,
        cursor: str | None,
    ) -> Page[AccountDirectoryRecord]:
        join_src = tables.accounts.outerjoin(
            tables.mule_scores,
            (tables.mule_scores.c.tenant_id == tables.accounts.c.tenant_id)
            & (tables.mule_scores.c.account_id == tables.accounts.c.id),
        )
        stmt = (
            select(
                tables.accounts.c.id,
                tables.accounts.c.tenant_id,
                tables.accounts.c.ifsc,
                tables.accounts.c.account_type,
                tables.accounts.c.status,
                tables.accounts.c.opened_at,
                tables.accounts.c.balance_paise,
                tables.mule_scores.c.score.label("mule_score"),
                tables.mule_scores.c.model.label("mule_model"),
                tables.mule_scores.c.top_reasons.label("top_reasons"),
            )
            .select_from(join_src)
            .where(tables.accounts.c.tenant_id == tenant_id)
        )
        if cursor is not None:
            pos_t, pos_id = decode_cursor(cursor, self._cursor_key)
            stmt = stmt.where(
                tuple_(tables.accounts.c.opened_at, tables.accounts.c.id) < tuple_(pos_t, pos_id)
            )
        stmt = stmt.order_by(tables.accounts.c.opened_at.desc(), tables.accounts.c.id.desc()).limit(limit + 1)
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = list((await conn.execute(stmt)).all())
        has_more = len(rows) > limit
        items = [
            AccountDirectoryRecord(
                tenant_id=r.tenant_id,
                id=r.id,
                ifsc=str(r.ifsc),
                account_type=str(r.account_type),
                status=str(r.status),
                opened_at=r.opened_at,
                balance_paise=int(r.balance_paise),
                mule_score=float(r.mule_score) if r.mule_score is not None else None,
                mule_model=str(r.mule_model) if r.mule_model is not None else None,
                top_reasons=tuple(r.top_reasons or ()),
            )
            for r in rows[:limit]
        ]
        nxt = (
            encode_cursor(items[-1].opened_at, items[-1].id, self._cursor_key) if has_more and items else None
        )
        return Page(items=items, next_cursor=nxt, has_more=has_more)

    async def create_case(self, cmd: CreateCaseCmd) -> CaseRecord:
        actor = cmd.actor
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            subject_account_id = cmd.subject_account_id
            if cmd.alert_id is not None:
                alert_row = (
                    await conn.execute(
                        select(tables.alerts).where(
                            tables.alerts.c.tenant_id == actor.tenant_id,
                            tables.alerts.c.id == cmd.alert_id,
                        )
                    )
                ).first()
                if alert_row is None:
                    msg = "Alert not found"
                    raise NotFoundError(msg)
                if alert_row.case_id is not None:
                    msg = "Alert is already linked to a case"
                    raise ConflictError(msg)
                if alert_row.status == AlertStatus.DISMISSED.value:
                    msg = "Dismissed alert cannot be promoted to a case"
                    raise ConflictError(msg)
                if subject_account_id is None:
                    subject_account_id = alert_row.subject_account_id

            case_id = new_id()
            case_num = await _next_case_number(conn, actor.tenant_id)
            row = (
                await conn.execute(
                    insert(tables.cases)
                    .values(
                        id=case_id,
                        tenant_id=actor.tenant_id,
                        case_number=case_num,
                        kind=cmd.kind.value,
                        status=CaseStatus.NEW.value,
                        priority=cmd.priority,
                        assignee_user_id=None,
                        subject_account_id=subject_account_id,
                        opened_at=cmd.at,
                        sla_due_at=case_sla_due(priority=cmd.priority, opened_at=cmd.at),
                        closed_at=None,
                        closure_reason=None,
                        version=1,
                    )
                    .returning(tables.cases)
                )
            ).one()

            if cmd.alert_id is not None:
                await conn.execute(
                    update(tables.alerts)
                    .where(
                        tables.alerts.c.tenant_id == actor.tenant_id,
                        tables.alerts.c.id == cmd.alert_id,
                    )
                    .values(status=AlertStatus.LINKED.value, case_id=case_id)
                )

            await conn.execute(
                insert(tables.case_events).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    case_id=case_id,
                    event="case.opened",
                    actor_type=actor.actor_type.value,
                    actor_id=actor.actor_id,
                    at=cmd.at,
                    details={
                        "kind": cmd.kind.value,
                        "priority": cmd.priority,
                        "alert_id": str(cmd.alert_id) if cmd.alert_id else None,
                    },
                )
            )
            if cmd.initial_note:
                await conn.execute(
                    insert(tables.case_notes).values(
                        id=new_id(),
                        tenant_id=actor.tenant_id,
                        case_id=case_id,
                        author_user_id=actor.user_id or actor.tenant_id,
                        body_enc=encrypt_note_body(
                            self._keyring, tenant_id=actor.tenant_id, body=cmd.initial_note
                        ),
                        created_at=cmd.at,
                    )
                )
            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    topic="case.opened",
                    payload={"case_id": str(case_id), "case_number": case_num},
                    occurred_at=cmd.at,
                    published_at=None,
                    attempts=0,
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=cmd.at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="case.created",
                    entity_type="CASE",
                    entity_id=str(case_id),
                    request_id=actor.request_id,
                    payload={"case_number": case_num, "kind": cmd.kind.value},
                ),
            )
            return _row_to_case(row)

    async def list_cases(
        self,
        *,
        tenant_id: UUID,
        status: CaseStatus | None,
        limit: int,
        cursor: str | None,
    ) -> Page[CaseRecord]:
        stmt = select(tables.cases).where(tables.cases.c.tenant_id == tenant_id)
        if status is not None:
            stmt = stmt.where(tables.cases.c.status == status.value)
        if cursor is not None:
            pos_t, pos_id = decode_cursor(cursor, self._cursor_key)
            stmt = stmt.where(tuple_(tables.cases.c.opened_at, tables.cases.c.id) < tuple_(pos_t, pos_id))
        stmt = stmt.order_by(tables.cases.c.opened_at.desc(), tables.cases.c.id.desc()).limit(limit + 1)
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = list((await conn.execute(stmt)).all())
        has_more = len(rows) > limit
        items = [_row_to_case(r) for r in rows[:limit]]
        nxt = (
            encode_cursor(items[-1].opened_at, items[-1].id, self._cursor_key) if has_more and items else None
        )
        return Page(items=items, next_cursor=nxt, has_more=has_more)

    async def get_case_detail(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
    ) -> tuple[CaseRecord, list[AlertRecord], list[CaseNoteRecord], list[CaseEventRecord]] | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            c_row = (
                await conn.execute(
                    select(tables.cases).where(
                        tables.cases.c.tenant_id == tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if c_row is None:
                return None

            alerts = [
                _row_to_alert(r)
                for r in (
                    await conn.execute(
                        select(tables.alerts).where(
                            tables.alerts.c.tenant_id == tenant_id,
                            tables.alerts.c.case_id == case_id,
                        )
                    )
                ).all()
            ]
            notes = [
                CaseNoteRecord(
                    id=r.id,
                    tenant_id=r.tenant_id,
                    case_id=r.case_id,
                    author_user_id=r.author_user_id,
                    body=read_note_body(self._keyring, r),
                    created_at=r.created_at,
                )
                for r in (
                    await conn.execute(
                        select(tables.case_notes)
                        .where(
                            tables.case_notes.c.tenant_id == tenant_id,
                            tables.case_notes.c.case_id == case_id,
                        )
                        .order_by(tables.case_notes.c.created_at.asc())
                    )
                ).all()
            ]
            events = [
                CaseEventRecord(
                    id=r.id,
                    tenant_id=r.tenant_id,
                    case_id=r.case_id,
                    event=str(r.event),
                    actor_type=ActorType(r.actor_type),
                    actor_id=str(r.actor_id),
                    at=r.at,
                    details=dict(r.details or {}),
                )
                for r in (
                    await conn.execute(
                        select(tables.case_events)
                        .where(
                            tables.case_events.c.tenant_id == tenant_id,
                            tables.case_events.c.case_id == case_id,
                        )
                        .order_by(tables.case_events.c.at.asc())
                    )
                ).all()
            ]
            return _row_to_case(c_row), alerts, notes, events

    async def assign_case(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        assignee_user_id: UUID,
        expected_version: int,
        at: datetime,
    ) -> CaseRecord:
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.cases).where(
                        tables.cases.c.tenant_id == actor.tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if cur is None:
                msg = "Case not found"
                raise NotFoundError(msg)
            ensure_case_open(CaseStatus(cur.status))
            # The assignee must be an active member of the case's tenant. memberships is
            # tenant-RLS scoped, so another tenant's user is invisible here and gets the
            # same 404 as a non-existent user (R15).
            member = (
                await conn.execute(
                    select(tables.memberships.c.user_id)
                    .where(
                        tables.memberships.c.tenant_id == actor.tenant_id,
                        tables.memberships.c.user_id == assignee_user_id,
                        tables.memberships.c.active.is_(True),
                    )
                    .limit(1)
                )
            ).first()
            if member is None:
                msg = "Assignee not found"
                raise NotFoundError(msg)

            nxt_status = (
                CaseStatus.IN_REVIEW if cur.status == CaseStatus.NEW.value else CaseStatus(cur.status)
            )
            upd = (
                await conn.execute(
                    update(tables.cases)
                    .where(
                        tables.cases.c.tenant_id == actor.tenant_id,
                        tables.cases.c.id == case_id,
                        tables.cases.c.version == expected_version,
                    )
                    .values(
                        assignee_user_id=assignee_user_id,
                        status=nxt_status.value,
                        version=expected_version + 1,
                    )
                    .returning(tables.cases)
                )
            ).first()
            if upd is None:
                msg = "Case version conflict"
                raise ConflictError(msg)

            await conn.execute(
                insert(tables.case_events).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    case_id=case_id,
                    event="case.assigned",
                    actor_type=actor.actor_type.value,
                    actor_id=actor.actor_id,
                    at=at,
                    details={"assignee_user_id": str(assignee_user_id)},
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="case.assigned",
                    entity_type="CASE",
                    entity_id=str(case_id),
                    request_id=actor.request_id,
                    payload={"assignee_user_id": str(assignee_user_id)},
                ),
            )
            return _row_to_case(upd)

    async def add_case_note(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        body: str,
        at: datetime,
    ) -> CaseNoteRecord:
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.cases.c.id).where(
                        tables.cases.c.tenant_id == actor.tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if cur is None:
                msg = "Case not found"
                raise NotFoundError(msg)

            note_id = new_id()
            author_uuid = actor.user_id or actor.tenant_id
            await conn.execute(
                insert(tables.case_notes).values(
                    id=note_id,
                    tenant_id=actor.tenant_id,
                    case_id=case_id,
                    author_user_id=author_uuid,
                    body_enc=encrypt_note_body(self._keyring, tenant_id=actor.tenant_id, body=body),
                    created_at=at,
                )
            )
            await conn.execute(
                insert(tables.case_events).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    case_id=case_id,
                    event="case.note_added",
                    actor_type=actor.actor_type.value,
                    actor_id=actor.actor_id,
                    at=at,
                    details={"note_id": str(note_id)},
                )
            )
            # R20: audited in the same transaction; the note body itself is not copied into
            # the audit payload (it can contain customer details).
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="case.note_added",
                    entity_type="CASE",
                    entity_id=str(case_id),
                    request_id=actor.request_id,
                    payload={"note_id": str(note_id)},
                ),
            )
            return CaseNoteRecord(
                id=note_id,
                tenant_id=actor.tenant_id,
                case_id=case_id,
                author_user_id=author_uuid,
                body=body,
                created_at=at,
            )

    async def close_case(self, cmd: CloseCaseCmd) -> tuple[CaseRecord, bool]:
        target = validate_case_closure_status(cmd.closure_status)
        actor = cmd.actor
        case_id = cmd.case_id
        closure_reason = cmd.closure_reason
        expected_version = cmd.expected_version
        at = cmd.at
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.cases).where(
                        tables.cases.c.tenant_id == actor.tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if cur is None:
                msg = "Case not found"
                raise NotFoundError(msg)
            ensure_case_open(CaseStatus(cur.status))

            str_check_scheduled = False
            if cur.kind == CaseKind.MULE_SUSPECT.value and target is CaseStatus.CLOSED_CONFIRMED:
                str_ready = (
                    await conn.execute(
                        select(tables.str_reports.c.id).where(
                            tables.str_reports.c.tenant_id == actor.tenant_id,
                            tables.str_reports.c.case_id == case_id,
                            tables.str_reports.c.status.in_(
                                [StrReportStatus.READY.value, StrReportStatus.FILED_SIMULATED.value]
                            ),
                        )
                    )
                ).first()
                if str_ready is None:
                    str_check_scheduled = True
                    await conn.execute(
                        insert(tables.jobs).values(
                            id=new_id(),
                            tenant_id=actor.tenant_id,
                            kind="str.check_due",
                            payload={"case_id": str(case_id)},
                            status="QUEUED",
                            priority=3,
                            run_at=at + timedelta(days=7),
                            attempts=0,
                            max_attempts=5,
                            dedupe_key=f"str_check:{case_id}",
                            created_at=at,
                        )
                    )

            upd = (
                await conn.execute(
                    update(tables.cases)
                    .where(
                        tables.cases.c.tenant_id == actor.tenant_id,
                        tables.cases.c.id == case_id,
                        tables.cases.c.version == expected_version,
                    )
                    .values(
                        status=target.value,
                        closed_at=at,
                        closure_reason=closure_reason,
                        version=expected_version + 1,
                    )
                    .returning(tables.cases)
                )
            ).first()
            if upd is None:
                msg = "Case version conflict"
                raise ConflictError(msg)

            await conn.execute(
                insert(tables.case_events).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    case_id=case_id,
                    event="case.closed",
                    actor_type=actor.actor_type.value,
                    actor_id=actor.actor_id,
                    at=at,
                    details={"status": target.value, "str_check_scheduled": str_check_scheduled},
                )
            )
            await conn.execute(
                insert(tables.outbox).values(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    topic="case.closed",
                    payload={"case_id": str(case_id), "status": target.value},
                    occurred_at=at,
                    published_at=None,
                    attempts=0,
                )
            )
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="case.closed",
                    entity_type="CASE",
                    entity_id=str(case_id),
                    request_id=actor.request_id,
                    payload={"status": target.value, "reason": closure_reason},
                ),
            )
            return _row_to_case(upd), str_check_scheduled
