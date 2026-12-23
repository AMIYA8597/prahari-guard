"""In-memory InvestigatorRepository fake for Phase B12 unit and API tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from prahari.adapters.config_files import default_sop_config
from prahari.core.errors import ForbiddenError, NotFoundError
from prahari.core.ids import new_id
from prahari.core.timeutil import ensure_utc
from prahari.domain.audit import (
    GENESIS_PREV_HASH,
    AuditBody,
    AuditChainRow,
    VerifyAuditResult,
    compute_audit_hash,
    verify_audit_chain,
)
from prahari.domain.enums import (
    ActorType,
    DraftStatus,
    HoldState,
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
from prahari.ports.investigator import (
    AiDraftRecord,
    AuditLogRecord,
    CreateDraftCmd,
    EvidenceBundle,
    InvestigatorActor,
    NcrpReportRecord,
    StrReportRecord,
)


class InMemoryInvestigatorRepository:
    """In-memory fake implementing `InvestigatorRepository` for API and workflow tests."""

    def __init__(self) -> None:
        self.cases: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.alerts: dict[tuple[UUID, UUID], list[dict[str, Any]]] = {}
        self.txns: dict[tuple[UUID, UUID], list[dict[str, Any]]] = {}
        self.holds: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.drafts: dict[UUID, AiDraftRecord] = {}
        self.str_reports: dict[UUID, StrReportRecord] = {}
        self.ncrp_reports: dict[UUID, NcrpReportRecord] = {}
        self.audit_rows: list[AuditLogRecord] = []

    def seed_case_bundle(  # noqa: PLR0913  # test fixture helper
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        case_number: str,
        alert_id: UUID,
        txn_id: UUID,
        hold_id: UUID | None = None,
    ) -> dict[str, str]:
        self.cases[(tenant_id, case_id)] = {
            "id": case_id,
            "tenant_id": tenant_id,
            "case_number": case_number,
            "kind": "MULE_SUSPECT",
        }
        self.alerts[(tenant_id, case_id)] = [
            {
                "id": alert_id,
                "kind": "PAYEE_MULE_RISK",
                "severity": "HIGH",
                "score": 0.91,
                "reason_codes": ["PAYEE_FAN_IN_HIGH", "PAYEE_PASS_THROUGH_FAST"],
            }
        ]
        self.txns[(tenant_id, case_id)] = [
            {
                "id": txn_id,
                "rail": "UPI",
                "direction": "CREDIT",
                "amount_paise": 250_000,
                "rrn": "610012345678",
            }
        ]
        ids = {
            "alert": build_evidence_id("ALERT", alert_id),
            "txn": build_evidence_id("TXN", txn_id),
            "sop": build_evidence_id("SOPRULE", default_sop_config().sop_version),
        }
        if hold_id is not None:
            self.holds[(tenant_id, hold_id)] = {
                "id": hold_id,
                "case_id": case_id,
                "account_id": new_id(),
                "scope": "AMOUNT",
                "amount_paise": 250_000,
                "basis": "SUSPECTED_MULE_TRANSACTION",
                "reason_codes": ["PAYEE_MULE_SCORE_HIGH"],
                "linked_txn_refs": ["TXN-MULE-1"],
                "state": HoldState.CONTINUED_REPORTED,
            }
            ids["hold"] = build_evidence_id("HOLD", hold_id)
        return ids

    def append_audit(  # noqa: PLR0913  # test audit chain helper
        self,
        *,
        tenant_id: UUID | None,
        at: datetime,
        actor: InvestigatorActor,
        action: str,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any],
    ) -> None:
        tenant_chain = [r for r in self.audit_rows if r.tenant_id == tenant_id]
        seq = (tenant_chain[-1].seq + 1) if tenant_chain else 1
        prev = tenant_chain[-1].hash if tenant_chain else GENESIS_PREV_HASH
        at_utc = ensure_utc(at)
        body = AuditBody(
            tenant_id=tenant_id,
            seq=seq,
            occurred_at=at_utc,
            actor_type=actor.actor_type.value,
            actor_id=actor.actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=actor.request_id,
            payload=payload,
        )
        digest = compute_audit_hash(prev, body)
        self.audit_rows.append(
            AuditLogRecord(
                id=len(self.audit_rows) + 1,
                tenant_id=tenant_id,
                seq=seq,
                occurred_at=at_utc,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                request_id=actor.request_id,
                payload=payload,
                prev_hash=prev,
                hash=digest,
            )
        )

    async def get_evidence_bundle(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        now: datetime,
    ) -> EvidenceBundle | None:
        c = self.cases.get((tenant_id, case_id))
        if c is None:
            return None
        items: list[EvidenceItem] = []
        for a in self.alerts.get((tenant_id, case_id), []):
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("ALERT", a["id"]),
                    kind="ALERT",
                    summary=f"Alert {a['kind']} ({a['severity']})",
                    data=a,
                )
            )
        for t in self.txns.get((tenant_id, case_id), []):
            items.append(
                EvidenceItem(
                    evidence_id=build_evidence_id("TXN", t["id"]),
                    kind="TXN",
                    summary=f"{t['rail']} {t['direction']} {t['amount_paise']}p",
                    data=t,
                )
            )
        for (ht, hid), h in self.holds.items():
            if ht == tenant_id and h["case_id"] == case_id:
                items.append(
                    EvidenceItem(
                        evidence_id=build_evidence_id("HOLD", hid),
                        kind="HOLD",
                        summary=f"Hold {h['scope']} ({h['state'].value})",
                        data={
                            "scope": h["scope"],
                            "amount_paise": h["amount_paise"],
                            "state": h["state"].value,
                        },
                    )
                )
        cfg = default_sop_config()
        items.append(
            EvidenceItem(
                evidence_id=build_evidence_id("SOPRULE", cfg.sop_version),
                kind="SOPRULE",
                summary=f"SOP baseline {cfg.sop_version}",
                data={"sop_version": cfg.sop_version, "min_amount_paise": cfg.min_amount_paise},
            )
        )
        return EvidenceBundle(
            case_id=case_id,
            tenant_id=tenant_id,
            case_number=c["case_number"],
            generated_at=ensure_utc(now),
            items=tuple(items),
        )

    async def create_draft(self, cmd: CreateDraftCmd) -> AiDraftRecord:
        bundle = await self.get_evidence_bundle(
            tenant_id=cmd.actor.tenant_id,
            case_id=cmd.case_id,
            now=cmd.now,
        )
        if bundle is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        validate_draft_claims(cmd.claims, [i.evidence_id for i in bundle.items])
        did = new_id()
        rec = AiDraftRecord(
            id=did,
            tenant_id=cmd.actor.tenant_id,
            case_id=cmd.case_id,
            kind=cmd.kind,
            language=cmd.language,
            content={
                "claims": [{"text": c.text, "evidence_ids": list(c.evidence_ids)} for c in cmd.claims],
                "body": cmd.body,
            },
            model=cmd.model,
            prompt_version=cmd.prompt_version,
            status=DraftStatus.DRAFT,
            created_by=cmd.actor.actor_id,
            reviewed_by=None,
            reviewed_at=None,
            review_comment=None,
            created_at=ensure_utc(cmd.now),
        )
        self.drafts[did] = rec
        self.append_audit(
            tenant_id=cmd.actor.tenant_id,
            at=cmd.now,
            actor=cmd.actor,
            action="ai_draft.created",
            entity_type="AI_DRAFT",
            entity_id=str(did),
            payload={"case_id": str(cmd.case_id)},
        )
        return rec

    async def review_draft(
        self,
        *,
        actor: InvestigatorActor,
        draft_id: UUID,
        approve: bool,
        comment: str | None,
        now: datetime,
    ) -> AiDraftRecord:
        cur = self.drafts.get(draft_id)
        if cur is None or cur.tenant_id != actor.tenant_id:
            msg = "AI draft not found"
            raise NotFoundError(msg)
        if approve and (
            cur.created_by == actor.actor_id
            or (actor.user_id is not None and cur.created_by == f"user:{actor.user_id}")
        ):
            msg = "Maker-checker violation: draft creator cannot approve own AI draft"
            raise ForbiddenError(msg)
        nxt = validate_draft_transition(cur.status, approve=approve)
        upd = AiDraftRecord(
            id=cur.id,
            tenant_id=cur.tenant_id,
            case_id=cur.case_id,
            kind=cur.kind,
            language=cur.language,
            content=cur.content,
            model=cur.model,
            prompt_version=cur.prompt_version,
            status=nxt,
            created_by=cur.created_by,
            reviewed_by=actor.user_id,
            reviewed_at=ensure_utc(now),
            review_comment=comment,
            created_at=cur.created_at,
        )
        self.drafts[draft_id] = upd
        self.append_audit(
            tenant_id=actor.tenant_id,
            at=now,
            actor=actor,
            action="ai_draft.approved" if approve else "ai_draft.rejected",
            entity_type="AI_DRAFT",
            entity_id=str(draft_id),
            payload={"status": nxt.value},
        )
        return upd

    async def create_str_report(
        self,
        *,
        actor: InvestigatorActor,
        case_id: UUID,
        summary: str | None,
        now: datetime,
    ) -> StrReportRecord:
        bundle = await self.get_evidence_bundle(tenant_id=actor.tenant_id, case_id=case_id, now=now)
        if bundle is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        assert actor.user_id is not None
        rid = new_id()
        payload = build_str_payload(
            StrBuildContext(
                report_id=rid,
                tenant_code=actor.tenant_code,
                case_id=case_id,
                case_number=bundle.case_number,
                case_kind="MULE_SUSPECT",
                generated_at=now,
                total_flagged_paise=250_000,
                evidence_ids=tuple(i.evidence_id for i in bundle.items),
                narrative=summary or f"Suspicious flow on {bundle.case_number}",
                indicators=("PAYEE_FAN_IN_HIGH",),
            )
        )
        rec = StrReportRecord(
            id=rid,
            tenant_id=actor.tenant_id,
            case_id=case_id,
            status=StrReportStatus.DRAFT,
            payload=payload,
            created_by=actor.user_id,
            approved_by=None,
            filed_at=None,
            created_at=ensure_utc(now),
        )
        self.str_reports[rid] = rec
        self.append_audit(
            tenant_id=actor.tenant_id,
            at=now,
            actor=actor,
            action="str_report.created",
            entity_type="STR_REPORT",
            entity_id=str(rid),
            payload={"case_id": str(case_id)},
        )
        return rec

    async def approve_str_report(
        self,
        *,
        actor: InvestigatorActor,
        report_id: UUID,
        now: datetime,
    ) -> StrReportRecord:
        cur = self.str_reports.get(report_id)
        if cur is None or cur.tenant_id != actor.tenant_id:
            msg = "STR report not found"
            raise NotFoundError(msg)
        assert actor.user_id is not None
        nxt = validate_str_approval(
            current_status=cur.status,
            created_by=cur.created_by,
            approver_id=actor.user_id,
        )
        upd = StrReportRecord(
            id=cur.id,
            tenant_id=cur.tenant_id,
            case_id=cur.case_id,
            status=nxt,
            payload=cur.payload,
            created_by=cur.created_by,
            approved_by=actor.user_id,
            filed_at=cur.filed_at,
            created_at=cur.created_at,
        )
        self.str_reports[report_id] = upd
        self.append_audit(
            tenant_id=actor.tenant_id,
            at=now,
            actor=actor,
            action="str_report.approved",
            entity_type="STR_REPORT",
            entity_id=str(report_id),
            payload={"status": nxt.value},
        )
        return upd

    async def get_str_report(
        self,
        *,
        tenant_id: UUID,
        report_id: UUID,
    ) -> StrReportRecord | None:
        rec = self.str_reports.get(report_id)
        if rec is None or rec.tenant_id != tenant_id:
            return None
        return rec

    async def create_ncrp_report(
        self,
        *,
        actor: InvestigatorActor,
        hold_id: UUID,
        ack_ref: str | None,
        now: datetime,
    ) -> NcrpReportRecord:
        h = self.holds.get((actor.tenant_id, hold_id))
        if h is None:
            msg = "Hold not found"
            raise NotFoundError(msg)
        validate_ncrp_hold_state(h["state"])
        rid = new_id()
        payload = build_ncrp_payload(
            NcrpBuildContext(
                report_id=rid,
                tenant_code=actor.tenant_code,
                hold_id=hold_id,
                account_id=h["account_id"],
                scope=h["scope"],
                amount_paise=h["amount_paise"],
                basis=h["basis"],
                reason_codes=tuple(h["reason_codes"]),
                linked_txn_refs=tuple(h["linked_txn_refs"]),
                ack_ref=ack_ref,
                generated_at=now,
            )
        )
        rec = NcrpReportRecord(
            id=rid,
            tenant_id=actor.tenant_id,
            hold_id=hold_id,
            payload=payload,
            status=NcrpReportStatus.SUBMITTED_SIMULATED,
            submitted_at=ensure_utc(now),
            created_at=ensure_utc(now),
        )
        self.ncrp_reports[rid] = rec
        return rec

    async def list_drafts(self, *, tenant_id: UUID, case_id: UUID) -> list[AiDraftRecord] | None:
        if (tenant_id, case_id) not in self.cases:
            return None
        rows = [d for d in self.drafts.values() if d.tenant_id == tenant_id and d.case_id == case_id]
        rows.sort(key=lambda d: d.created_at, reverse=True)
        return rows

    async def list_str_reports(self, *, tenant_id: UUID, limit: int) -> list[StrReportRecord]:
        rows = [r for r in self.str_reports.values() if r.tenant_id == tenant_id]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[:limit]

    async def list_ncrp_reports(self, *, tenant_id: UUID, limit: int) -> list[NcrpReportRecord]:
        rows = [r for r in self.ncrp_reports.values() if r.tenant_id == tenant_id]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows[:limit]

    async def get_ncrp_report(
        self,
        *,
        tenant_id: UUID,
        report_id: UUID,
    ) -> NcrpReportRecord | None:
        rec = self.ncrp_reports.get(report_id)
        if rec is None or rec.tenant_id != tenant_id:
            return None
        return rec

    async def list_audit_log(
        self,
        *,
        tenant_id: UUID,
        entity_type: str | None,
        entity_id: str | None,
        limit: int,
    ) -> list[AuditLogRecord]:
        out = [
            r
            for r in self.audit_rows
            if r.tenant_id == tenant_id
            and (entity_type is None or r.entity_type == entity_type)
            and (entity_id is None or r.entity_id == entity_id)
        ]
        out.sort(key=lambda r: r.seq, reverse=True)
        return out[:limit]

    async def verify_audit(
        self, *, tenant_id: UUID | None, from_seq: int = 1, limit: int = 5000
    ) -> VerifyAuditResult:
        rows = [
            AuditChainRow(
                seq=r.seq,
                occurred_at=r.occurred_at,
                tenant_id=r.tenant_id,
                actor_type=r.actor_type.value if isinstance(r.actor_type, ActorType) else str(r.actor_type),
                actor_id=r.actor_id,
                action=r.action,
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                request_id=r.request_id,
                payload=r.payload,
                prev_hash=r.prev_hash,
                hash=r.hash,
            )
            for r in sorted((x for x in self.audit_rows if x.tenant_id == tenant_id), key=lambda x: x.seq)
        ]
        prev = GENESIS_PREV_HASH
        if from_seq > 1:
            anchors = [r.hash for r in rows if r.seq == from_seq - 1]
            if not anchors:
                return VerifyAuditResult(
                    ok=False, checked_count=0, broken_at_seq=from_seq - 1, reason="anchor not found"
                )
            prev = anchors[0]
        window = [r for r in rows if r.seq >= from_seq]
        res = verify_audit_chain(window[:limit], start_seq=from_seq, start_prev_hash=prev)
        if res.ok and len(window) > limit:
            return replace(res, next_from_seq=from_seq + limit)
        return res
