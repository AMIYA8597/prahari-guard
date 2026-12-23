"""Postgres SQLAlchemy Core implementation of InvestigatorRepository and audit verifier."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prahari.adapters.config_files import default_sop_config
from prahari.adapters.db import tables
from prahari.adapters.db.audit import AuditWriteInput, append_audit_entry
from prahari.adapters.db.case_note_crypto import read_note_body
from prahari.adapters.db.uow import platform_tx, tenant_tx
from prahari.core.crypto import AesGcmKeyring
from prahari.core.errors import ConflictError, ForbiddenError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.timeutil import ensure_utc
from prahari.domain.audit import GENESIS_PREV_HASH, AuditChainRow, VerifyAuditResult, verify_audit_chain
from prahari.domain.enums import (
    ActorType,
    DraftKind,
    DraftStatus,
    HoldState,
    Language,
    NcrpReportStatus,
    StrReportStatus,
)
from prahari.domain.investigator import (
    EvidenceItem,
    NcrpBuildContext,
    StrBuildContext,
    build_evidence_id,
    build_ncrp_payload,
    build_str_payload,
    validate_draft_claims,
    validate_draft_transition,
    validate_ncrp_hold_state,
    validate_str_approval,
)
from prahari.domain.sop_config import SopConfig
from prahari.ports.investigator import (
    AiDraftRecord,
    AuditLogRecord,
    CreateDraftCmd,
    EvidenceBundle,
    InvestigatorActor,
    NcrpReportRecord,
    StrReportRecord,
)


async def _collect_case_items(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    case_row: Any,
    cfg: SopConfig,
    keyring: AesGcmKeyring,
) -> tuple[list[EvidenceItem], int, list[str]]:
    items: list[EvidenceItem] = []
    indicators: list[str] = []
    flagged_paise = 0

    alert_rows = (
        await conn.execute(
            select(tables.alerts)
            .where(tables.alerts.c.tenant_id == tenant_id, tables.alerts.c.case_id == case_row.id)
            .order_by(tables.alerts.c.created_at.desc())
        )
    ).all()
    for a in alert_rows:
        indicators.extend(str(code) for code in (a.reason_codes or []))
        items.append(
            EvidenceItem(
                evidence_id=build_evidence_id("ALERT", a.id),
                kind="ALERT",
                summary=f"Alert {a.kind} ({a.severity})",
                data={
                    "kind": str(a.kind),
                    "severity": str(a.severity),
                    "score": float(a.score) if a.score is not None else None,
                    "reason_codes": list(a.reason_codes or []),
                },
            )
        )

    decision_ids = [a.decision_id for a in alert_rows if a.decision_id is not None]
    if decision_ids:
        dec_rows = (
            await conn.execute(
                select(tables.payment_decisions).where(
                    tables.payment_decisions.c.tenant_id == tenant_id,
                    tables.payment_decisions.c.id.in_(decision_ids),
                )
            )
        ).all()
        for d in dec_rows:
            flagged_paise += int(d.amount_paise)
            indicators.extend(str(c) for c in (d.reason_codes or []))
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("DECISION", d.id),
                    kind="DECISION",
                    summary=f"Decision {d.action} ({d.state}) ₹{int(d.amount_paise) / 100:.2f}",
                    data={
                        "txn_ref": d.txn_ref,
                        "amount_paise": int(d.amount_paise),
                        "action": str(d.action),
                        "state": str(d.state),
                    },
                )
            )

    if case_row.subject_account_id is not None:
        acct_id = case_row.subject_account_id
        feat = (
            await conn.execute(
                select(tables.mule_features).where(
                    tables.mule_features.c.tenant_id == tenant_id,
                    tables.mule_features.c.account_id == acct_id,
                )
            )
        ).first()
        if feat is not None:
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("MULEFEAT", acct_id),
                    kind="MULEFEAT",
                    summary=f"Mule features as of {ensure_utc(feat.as_of).isoformat()}",
                    data={
                        "credits_24h_count": int(feat.credits_24h_count),
                        "credits_24h_paise": int(feat.credits_24h_paise),
                        "distinct_payers_24h": int(feat.distinct_payers_24h),
                    },
                )
            )
        ms = (
            await conn.execute(
                select(tables.mule_scores).where(
                    tables.mule_scores.c.tenant_id == tenant_id,
                    tables.mule_scores.c.account_id == acct_id,
                )
            )
        ).first()
        if ms is not None:
            indicators.extend(str(r) for r in (ms.top_reasons or []))
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("MULESCORE", acct_id),
                    kind="MULESCORE",
                    summary=f"Mule score {float(ms.score):.4f} ({ms.model})",
                    data={"score": float(ms.score), "model": ms.model, "top_reasons": list(ms.top_reasons)},
                )
            )
        txn_rows = (
            await conn.execute(
                select(tables.transactions)
                .where(
                    tables.transactions.c.tenant_id == tenant_id,
                    tables.transactions.c.account_id == acct_id,
                )
                .order_by(tables.transactions.c.occurred_at.desc())
                .limit(20)
            )
        ).all()
        for t in txn_rows:
            if t.direction == "CREDIT":
                flagged_paise += int(t.amount_paise)
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("TXN", t.id),
                    kind="TXN",
                    summary=f"{t.rail} {t.direction} {int(t.amount_paise)}p",
                    data={
                        "txn_ref": t.txn_ref,
                        "rrn": t.rrn,
                        "rail": str(t.rail),
                        "direction": str(t.direction),
                        "amount_paise": int(t.amount_paise),
                    },
                )
            )

    hold_rows = (
        await conn.execute(
            select(tables.holds).where(
                tables.holds.c.tenant_id == tenant_id,
                tables.holds.c.case_id == case_row.id,
            )
        )
    ).all()
    for h in hold_rows:
        indicators.extend(str(c) for c in (h.reason_codes or []))
        items.append(
            EvidenceItem(
                evidence_id=build_evidence_id("HOLD", h.id),
                kind="HOLD",
                summary=f"SOP hold {h.scope} ({h.state})",
                data={"scope": h.scope, "amount_paise": h.amount_paise, "state": h.state},
            )
        )
    if hold_rows:
        hold_evts = (
            await conn.execute(
                select(tables.hold_events).where(
                    tables.hold_events.c.tenant_id == tenant_id,
                    tables.hold_events.c.hold_id.in_([h.id for h in hold_rows]),
                )
            )
        ).all()
        for he in hold_evts:
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("HOLDEVT", he.id),
                    kind="HOLDEVT",
                    summary=f"Hold event {he.event}",
                    data={"hold_id": str(he.hold_id), "event": he.event, "to_state": he.to_state},
                )
            )

    note_rows = (
        await conn.execute(
            select(tables.case_notes).where(
                tables.case_notes.c.tenant_id == tenant_id,
                tables.case_notes.c.case_id == case_row.id,
            )
        )
    ).all()
    for n in note_rows:
        items.append(
            EvidenceItem(
                evidence_id=build_evidence_id("NOTE", n.id),
                kind="NOTE",
                summary="Analyst case note",
                data={"author_user_id": str(n.author_user_id), "body": read_note_body(keyring, n)},
            )
        )

    items.append(
        EvidenceItem(
            evidence_id=build_evidence_id("SOPRULE", cfg.sop_version),
            kind="SOPRULE",
            summary=f"SOP baseline {cfg.sop_version} (min {cfg.min_amount_paise}p)",
            data={"sop_version": cfg.sop_version, "min_amount_paise": cfg.min_amount_paise},
        )
    )
    return items, flagged_paise, sorted(set(indicators))


class PostgresInvestigatorRepository:
    """SQLAlchemy Core repository for investigator bundles, AI drafts, STR/NCRP exports, and audit."""

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        keyring: AesGcmKeyring,
        sop_config: SopConfig | None = None,
    ) -> None:
        self._engine = engine
        self._keyring = keyring
        self._cfg = sop_config or default_sop_config()

    async def get_evidence_bundle(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        now: datetime,
    ) -> EvidenceBundle | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            case_row = (
                await conn.execute(
                    select(tables.cases).where(
                        tables.cases.c.tenant_id == tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if case_row is None:
                return None
            items, _flagged, _ind = await _collect_case_items(
                conn, tenant_id=tenant_id, case_row=case_row, cfg=self._cfg, keyring=self._keyring
            )
            return EvidenceBundle(
                case_id=case_id,
                tenant_id=tenant_id,
                case_number=str(case_row.case_number),
                generated_at=ensure_utc(now),
                items=tuple(items),
            )

    async def create_draft(self, cmd: CreateDraftCmd) -> AiDraftRecord:
        at = ensure_utc(cmd.now)
        async with tenant_tx(self._engine, cmd.actor.tenant_id) as conn:
            case_row = (
                await conn.execute(
                    select(tables.cases).where(
                        tables.cases.c.tenant_id == cmd.actor.tenant_id,
                        tables.cases.c.id == cmd.case_id,
                    )
                )
            ).first()
            if case_row is None:
                msg = "Case not found"
                raise NotFoundError(msg)

            items, _flagged, _ind = await _collect_case_items(
                conn, tenant_id=cmd.actor.tenant_id, case_row=case_row, cfg=self._cfg, keyring=self._keyring
            )
            validate_draft_claims(cmd.claims, [item.evidence_id for item in items])

            draft_id = new_id()
            content = {
                "claims": [{"text": c.text, "evidence_ids": list(c.evidence_ids)} for c in cmd.claims],
                "body": cmd.body,
            }
            row = (
                await conn.execute(
                    insert(tables.ai_drafts)
                    .values(
                        id=draft_id,
                        tenant_id=cmd.actor.tenant_id,
                        case_id=cmd.case_id,
                        kind=cmd.kind.value,
                        language=cmd.language.value,
                        content=content,
                        model=cmd.model,
                        prompt_version=cmd.prompt_version,
                        status=DraftStatus.DRAFT.value,
                        created_by=cmd.actor.actor_id,
                        reviewed_by=None,
                        reviewed_at=None,
                        review_comment=None,
                        created_at=at,
                    )
                    .returning(tables.ai_drafts)
                )
            ).one()
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=cmd.actor.tenant_id,
                    occurred_at=at,
                    actor_type=cmd.actor.actor_type,
                    actor_id=cmd.actor.actor_id,
                    action="ai_draft.created",
                    entity_type="AI_DRAFT",
                    entity_id=str(draft_id),
                    request_id=cmd.actor.request_id,
                    payload={"case_id": str(cmd.case_id), "kind": cmd.kind.value},
                ),
            )
            return _row_to_draft(row)

    async def list_drafts(self, *, tenant_id: UUID, case_id: UUID) -> list[AiDraftRecord] | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            case_row = (
                await conn.execute(
                    select(tables.cases.c.id).where(
                        tables.cases.c.tenant_id == tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if case_row is None:
                return None
            rows = (
                await conn.execute(
                    select(tables.ai_drafts)
                    .where(
                        tables.ai_drafts.c.tenant_id == tenant_id,
                        tables.ai_drafts.c.case_id == case_id,
                    )
                    .order_by(tables.ai_drafts.c.created_at.desc())
                )
            ).all()
            return [_row_to_draft(r) for r in rows]

    async def review_draft(
        self,
        *,
        actor: InvestigatorActor,
        draft_id: UUID,
        approve: bool,
        comment: str | None,
        now: datetime,
    ) -> AiDraftRecord:
        at = ensure_utc(now)
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.ai_drafts)
                    .where(
                        tables.ai_drafts.c.tenant_id == actor.tenant_id,
                        tables.ai_drafts.c.id == draft_id,
                    )
                    .with_for_update()
                )
            ).first()
            if cur is None:
                msg = "AI draft not found"
                raise NotFoundError(msg)
            if approve and (
                cur.created_by == actor.actor_id
                or (actor.user_id is not None and cur.created_by == f"user:{actor.user_id}")
            ):
                msg = "Maker-checker violation: draft creator cannot approve own AI draft"
                raise ForbiddenError(msg)
            next_status = validate_draft_transition(DraftStatus(cur.status), approve=approve)
            upd = (
                await conn.execute(
                    update(tables.ai_drafts)
                    .where(
                        tables.ai_drafts.c.id == draft_id,
                        tables.ai_drafts.c.status == cur.status,
                    )
                    .values(
                        status=next_status.value,
                        reviewed_by=actor.user_id,
                        reviewed_at=at,
                        review_comment=comment,
                    )
                    .returning(tables.ai_drafts)
                )
            ).first()
            if upd is None:
                msg = "AI draft was reviewed concurrently; reload and retry"
                raise ConflictError(msg)
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="ai_draft.approved" if approve else "ai_draft.rejected",
                    entity_type="AI_DRAFT",
                    entity_id=str(draft_id),
                    request_id=actor.request_id,
                    payload={"status": next_status.value},
                ),
            )
            return _row_to_draft(upd)

    async def create_str_report(
        self,
        *,
        actor: InvestigatorActor,
        case_id: UUID,
        summary: str | None,
        now: datetime,
    ) -> StrReportRecord:
        at = ensure_utc(now)
        if actor.user_id is None:
            msg = "STR report creation requires a human user principal"
            raise ForbiddenError(msg)
        creator_id = actor.user_id
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            case_row = (
                await conn.execute(
                    select(tables.cases).where(
                        tables.cases.c.tenant_id == actor.tenant_id,
                        tables.cases.c.id == case_id,
                    )
                )
            ).first()
            if case_row is None:
                msg = "Case not found"
                raise NotFoundError(msg)

            items, flagged_paise, indicators = await _collect_case_items(
                conn, tenant_id=actor.tenant_id, case_row=case_row, cfg=self._cfg, keyring=self._keyring
            )
            report_id = new_id()
            payload = build_str_payload(
                StrBuildContext(
                    report_id=report_id,
                    tenant_code=actor.tenant_code,
                    case_id=case_id,
                    case_number=str(case_row.case_number),
                    case_kind=str(case_row.kind),
                    generated_at=at,
                    total_flagged_paise=flagged_paise,
                    evidence_ids=tuple(item.evidence_id for item in items),
                    narrative=summary or f"Suspicious activity observed on case {case_row.case_number}",
                    indicators=tuple(indicators),
                )
            )
            row = (
                await conn.execute(
                    insert(tables.str_reports)
                    .values(
                        id=report_id,
                        tenant_id=actor.tenant_id,
                        case_id=case_id,
                        status=StrReportStatus.DRAFT.value,
                        payload=payload,
                        created_by=creator_id,
                        approved_by=None,
                        filed_at=None,
                        created_at=at,
                    )
                    .returning(tables.str_reports)
                )
            ).one()
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="str_report.created",
                    entity_type="STR_REPORT",
                    entity_id=str(report_id),
                    request_id=actor.request_id,
                    payload={"case_id": str(case_id)},
                ),
            )
            return _row_to_str(row)

    async def approve_str_report(
        self,
        *,
        actor: InvestigatorActor,
        report_id: UUID,
        now: datetime,
    ) -> StrReportRecord:
        at = ensure_utc(now)
        if actor.user_id is None:
            msg = "STR approval requires a human user principal"
            raise ForbiddenError(msg)
        approver_id = actor.user_id
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            cur = (
                await conn.execute(
                    select(tables.str_reports)
                    .where(
                        tables.str_reports.c.tenant_id == actor.tenant_id,
                        tables.str_reports.c.id == report_id,
                    )
                    .with_for_update()
                )
            ).first()
            if cur is None:
                msg = "STR report not found"
                raise NotFoundError(msg)
            next_status = validate_str_approval(
                current_status=StrReportStatus(cur.status),
                created_by=cur.created_by,
                approver_id=approver_id,
            )
            upd = (
                await conn.execute(
                    update(tables.str_reports)
                    .where(
                        tables.str_reports.c.id == report_id,
                        tables.str_reports.c.status == cur.status,
                    )
                    .values(status=next_status.value, approved_by=approver_id)
                    .returning(tables.str_reports)
                )
            ).first()
            if upd is None:
                msg = "STR report was approved concurrently; reload and retry"
                raise ConflictError(msg)
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="str_report.approved",
                    entity_type="STR_REPORT",
                    entity_id=str(report_id),
                    request_id=actor.request_id,
                    payload={"status": next_status.value},
                ),
            )
            return _row_to_str(upd)

    async def get_str_report(
        self,
        *,
        tenant_id: UUID,
        report_id: UUID,
    ) -> StrReportRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.str_reports).where(
                        tables.str_reports.c.tenant_id == tenant_id,
                        tables.str_reports.c.id == report_id,
                    )
                )
            ).first()
            return _row_to_str(row) if row is not None else None

    async def list_str_reports(self, *, tenant_id: UUID, limit: int) -> list[StrReportRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.str_reports)
                    .where(tables.str_reports.c.tenant_id == tenant_id)
                    .order_by(tables.str_reports.c.created_at.desc())
                    .limit(limit)
                )
            ).all()
            return [_row_to_str(r) for r in rows]

    async def create_ncrp_report(
        self,
        *,
        actor: InvestigatorActor,
        hold_id: UUID,
        ack_ref: str | None,
        now: datetime,
    ) -> NcrpReportRecord:
        at = ensure_utc(now)
        async with tenant_tx(self._engine, actor.tenant_id) as conn:
            hold_row = (
                await conn.execute(
                    select(tables.holds).where(
                        tables.holds.c.tenant_id == actor.tenant_id,
                        tables.holds.c.id == hold_id,
                    )
                )
            ).first()
            if hold_row is None:
                msg = "Hold not found"
                raise NotFoundError(msg)
            validate_ncrp_hold_state(HoldState(hold_row.state))

            report_id = new_id()
            payload = build_ncrp_payload(
                NcrpBuildContext(
                    report_id=report_id,
                    tenant_code=actor.tenant_code,
                    hold_id=hold_id,
                    account_id=hold_row.account_id,
                    scope=str(hold_row.scope),
                    amount_paise=int(hold_row.amount_paise) if hold_row.amount_paise is not None else None,
                    basis=str(hold_row.basis),
                    reason_codes=tuple(str(c) for c in (hold_row.reason_codes or [])),
                    linked_txn_refs=tuple(str(r) for r in (hold_row.linked_txn_refs or [])),
                    ack_ref=ack_ref or hold_row.ncrp_ack_ref,
                    generated_at=at,
                )
            )
            row = (
                await conn.execute(
                    insert(tables.ncrp_reports)
                    .values(
                        id=report_id,
                        tenant_id=actor.tenant_id,
                        hold_id=hold_id,
                        payload=payload,
                        status=NcrpReportStatus.SUBMITTED_SIMULATED.value,
                        submitted_at=at,
                        created_at=at,
                    )
                    .returning(tables.ncrp_reports)
                )
            ).one()
            await append_audit_entry(
                conn,
                AuditWriteInput(
                    tenant_id=actor.tenant_id,
                    occurred_at=at,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="ncrp_report.created",
                    entity_type="NCRP_REPORT",
                    entity_id=str(report_id),
                    request_id=actor.request_id,
                    payload={"hold_id": str(hold_id)},
                ),
            )
            return _row_to_ncrp(row)

    async def get_ncrp_report(
        self,
        *,
        tenant_id: UUID,
        report_id: UUID,
    ) -> NcrpReportRecord | None:
        async with tenant_tx(self._engine, tenant_id) as conn:
            row = (
                await conn.execute(
                    select(tables.ncrp_reports).where(
                        tables.ncrp_reports.c.tenant_id == tenant_id,
                        tables.ncrp_reports.c.id == report_id,
                    )
                )
            ).first()
            return _row_to_ncrp(row) if row is not None else None

    async def list_ncrp_reports(self, *, tenant_id: UUID, limit: int) -> list[NcrpReportRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            rows = (
                await conn.execute(
                    select(tables.ncrp_reports)
                    .where(tables.ncrp_reports.c.tenant_id == tenant_id)
                    .order_by(tables.ncrp_reports.c.created_at.desc())
                    .limit(limit)
                )
            ).all()
            return [_row_to_ncrp(r) for r in rows]

    async def list_audit_log(
        self,
        *,
        tenant_id: UUID,
        entity_type: str | None,
        entity_id: str | None,
        limit: int,
    ) -> list[AuditLogRecord]:
        async with tenant_tx(self._engine, tenant_id) as conn:
            conds: list[Any] = [tables.audit_log.c.tenant_id == tenant_id]
            if entity_type is not None:
                conds.append(tables.audit_log.c.entity_type == entity_type)
            if entity_id is not None:
                conds.append(tables.audit_log.c.entity_id == entity_id)
            rows = (
                await conn.execute(
                    select(tables.audit_log)
                    .where(and_(*conds))
                    .order_by(tables.audit_log.c.seq.desc())
                    .limit(limit)
                )
            ).all()
            return [_row_to_audit(r) for r in rows]

    async def verify_audit(
        self, *, tenant_id: UUID | None, from_seq: int = 1, limit: int = 5000
    ) -> VerifyAuditResult:
        """Verify at most ``limit`` chain entries starting at ``from_seq`` (bounded, resumable)."""
        ctx = tenant_tx(self._engine, tenant_id) if tenant_id is not None else platform_tx(self._engine)
        async with ctx as conn:
            cond = (
                tables.audit_log.c.tenant_id == tenant_id
                if tenant_id is not None
                else tables.audit_log.c.tenant_id.is_(None)
            )
            start_prev = GENESIS_PREV_HASH
            if from_seq > 1:
                anchor = (
                    await conn.execute(
                        select(tables.audit_log.c.hash).where(cond, tables.audit_log.c.seq == from_seq - 1)
                    )
                ).first()
                if anchor is None:
                    return VerifyAuditResult(
                        ok=False,
                        checked_count=0,
                        broken_at_seq=from_seq - 1,
                        reason=f"anchor entry seq {from_seq - 1} not found",
                    )
                start_prev = bytes(anchor.hash)
            rows = (
                await conn.execute(
                    select(tables.audit_log)
                    .where(cond, tables.audit_log.c.seq >= from_seq)
                    .order_by(tables.audit_log.c.seq.asc())
                    .limit(limit + 1)
                )
            ).all()
        more = len(rows) > limit
        chain = [
            AuditChainRow(
                seq=int(r.seq),
                occurred_at=ensure_utc(r.occurred_at),
                tenant_id=r.tenant_id,
                actor_type=str(r.actor_type),
                actor_id=str(r.actor_id),
                action=str(r.action),
                entity_type=str(r.entity_type),
                entity_id=str(r.entity_id),
                request_id=r.request_id,
                payload=dict(r.payload or {}),
                prev_hash=bytes(r.prev_hash),
                hash=bytes(r.hash),
            )
            for r in rows[:limit]
        ]
        # Hashing thousands of entries is CPU work: keep it off the event loop (R18).
        res = await asyncio.to_thread(
            verify_audit_chain, chain, start_seq=from_seq, start_prev_hash=start_prev
        )
        if res.ok and more:
            return replace(res, next_from_seq=from_seq + limit)
        return res


def _row_to_draft(r: Any) -> AiDraftRecord:
    return AiDraftRecord(
        id=r.id,
        tenant_id=r.tenant_id,
        case_id=r.case_id,
        kind=DraftKind(r.kind),
        language=Language(r.language),
        content=dict(r.content or {}),
        model=str(r.model),
        prompt_version=str(r.prompt_version),
        status=DraftStatus(r.status),
        created_by=str(r.created_by),
        reviewed_by=r.reviewed_by,
        reviewed_at=ensure_utc(r.reviewed_at) if r.reviewed_at is not None else None,
        review_comment=r.review_comment,
        created_at=ensure_utc(r.created_at),
    )


def _row_to_str(r: Any) -> StrReportRecord:
    return StrReportRecord(
        id=r.id,
        tenant_id=r.tenant_id,
        case_id=r.case_id,
        status=StrReportStatus(r.status),
        payload=dict(r.payload or {}),
        created_by=r.created_by,
        approved_by=r.approved_by,
        filed_at=ensure_utc(r.filed_at) if r.filed_at is not None else None,
        created_at=ensure_utc(r.created_at),
    )


def _row_to_ncrp(r: Any) -> NcrpReportRecord:
    return NcrpReportRecord(
        id=r.id,
        tenant_id=r.tenant_id,
        hold_id=r.hold_id,
        payload=dict(r.payload or {}),
        status=NcrpReportStatus(r.status),
        submitted_at=ensure_utc(r.submitted_at) if r.submitted_at is not None else None,
        created_at=ensure_utc(r.created_at),
    )


def _row_to_audit(r: Any) -> AuditLogRecord:
    return AuditLogRecord(
        id=int(r.id),
        tenant_id=r.tenant_id,
        seq=int(r.seq),
        occurred_at=ensure_utc(r.occurred_at),
        actor_type=ActorType(r.actor_type),
        actor_id=str(r.actor_id),
        action=str(r.action),
        entity_type=str(r.entity_type),
        entity_id=str(r.entity_id),
        request_id=r.request_id,
        payload=dict(r.payload or {}),
        prev_hash=bytes(r.prev_hash),
        hash=bytes(r.hash),
    )
