"""In-memory CasesRepository fake for Phase B8 unit and API tests."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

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
from prahari.domain.enums import ActorType, AlertKind, AlertStatus, CaseKind, CaseStatus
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


class InMemoryCasesRepository:
    """In-memory implementation of `CasesRepository` mirroring Postgres semantics."""

    def __init__(self, cursor_signing_key: bytes = b"k" * 32) -> None:
        self._cursor_key = cursor_signing_key
        self.accounts: dict[tuple[UUID, UUID], AccountDirectoryRecord] = {}
        self.profiles: dict[tuple[UUID, UUID], MuleProfileRecord] = {}
        self.alerts: dict[tuple[UUID, UUID], AlertRecord] = {}
        self.alerts_by_dedupe: dict[tuple[UUID, str], UUID] = {}
        self.cases: dict[tuple[UUID, UUID], CaseRecord] = {}
        self.notes: dict[tuple[UUID, UUID], list[CaseNoteRecord]] = {}
        self.events: dict[tuple[UUID, UUID], list[CaseEventRecord]] = {}
        self.case_seq: dict[UUID, int] = {}
        self.ready_str_case_ids: set[UUID] = set()
        self.outbox: list[dict[str, Any]] = []
        self.str_check_jobs: list[UUID] = []
        # (tenant_id, user_id) pairs with an active membership; mirrors prahari.memberships.
        self.members: set[tuple[UUID, UUID]] = set()

    def register_member(self, tenant_id: UUID, user_id: UUID) -> None:
        self.members.add((tenant_id, user_id))

    async def upsert_mule_evaluation(self, cmd: UpsertMuleEvalCmd) -> MuleProfileRecord:
        prof = MuleProfileRecord(
            tenant_id=cmd.tenant_id,
            account_id=cmd.account_id,
            as_of=cmd.evaluated_at,
            features=cmd.features,
            score=round(cmd.score_result.score, 4),
            model=cmd.score_result.model_label,
            top_reasons=cmd.score_result.top_reasons,
        )
        self.profiles[(cmd.tenant_id, cmd.account_id)] = prof
        existing_acct = self.accounts.get((cmd.tenant_id, cmd.account_id))
        self.accounts[(cmd.tenant_id, cmd.account_id)] = AccountDirectoryRecord(
            tenant_id=cmd.tenant_id,
            id=cmd.account_id,
            ifsc=existing_acct.ifsc if existing_acct else "PRBA0000001",
            account_type=existing_acct.account_type if existing_acct else "SAVINGS",
            status=existing_acct.status if existing_acct else "ACTIVE",
            opened_at=existing_acct.opened_at if existing_acct else cmd.evaluated_at,
            balance_paise=existing_acct.balance_paise if existing_acct else 0,
            mule_score=prof.score,
            mule_model=prof.model,
            top_reasons=prof.top_reasons,
        )
        sev = classify_mule_alert_severity(cmd.score_result.score)
        if sev is not None:
            open_case = next(
                (
                    c
                    for (tid, _), c in self.cases.items()
                    if tid == cmd.tenant_id
                    and c.subject_account_id == cmd.account_id
                    and c.status not in TERMINAL_CASE_STATUSES
                ),
                None,
            )
            if open_case is None:
                seq = self.case_seq.get(cmd.tenant_id, 0) + 1
                self.case_seq[cmd.tenant_id] = seq
                prio = severity_to_priority(sev)
                cid = new_id()
                open_case = CaseRecord(
                    id=cid,
                    tenant_id=cmd.tenant_id,
                    case_number=f"CASE-{seq:06d}",
                    kind=CaseKind.MULE_SUSPECT,
                    status=CaseStatus.NEW,
                    priority=prio,
                    assignee_user_id=None,
                    subject_account_id=cmd.account_id,
                    opened_at=cmd.evaluated_at,
                    sla_due_at=case_sla_due(priority=prio, opened_at=cmd.evaluated_at),
                    closed_at=None,
                    closure_reason=None,
                    version=1,
                )
                self.cases[(cmd.tenant_id, cid)] = open_case
                self.notes[(cmd.tenant_id, cid)] = []
                self.events[(cmd.tenant_id, cid)] = [
                    CaseEventRecord(
                        id=new_id(),
                        tenant_id=cmd.tenant_id,
                        case_id=cid,
                        event="case.opened",
                        actor_type=ActorType.SYSTEM,
                        actor_id="mule-monitor",
                        at=cmd.evaluated_at,
                        details={"score": prof.score},
                    )
                ]
            dkey = alert_dedupe_key(
                kind=AlertKind.PAYEE_MULE_RISK, subject_id=cmd.account_id, at=cmd.evaluated_at
            )
            existing_aid = self.alerts_by_dedupe.get((cmd.tenant_id, dkey))
            aid = existing_aid or new_id()
            self.alerts_by_dedupe[(cmd.tenant_id, dkey)] = aid
            created_at = self.alerts[(cmd.tenant_id, aid)].created_at if existing_aid else cmd.evaluated_at
            self.alerts[(cmd.tenant_id, aid)] = AlertRecord(
                id=aid,
                tenant_id=cmd.tenant_id,
                kind=AlertKind.PAYEE_MULE_RISK,
                severity=sev,
                subject_account_id=cmd.account_id,
                decision_id=None,
                score=prof.score,
                reason_codes=prof.top_reasons,
                dedupe_key=dkey,
                status=AlertStatus.LINKED,
                case_id=open_case.id,
                created_at=created_at,
            )
        return prof

    async def get_mule_profile(self, *, tenant_id: UUID, account_id: UUID) -> MuleProfileRecord | None:
        return self.profiles.get((tenant_id, account_id))

    async def list_alerts(
        self, *, tenant_id: UUID, status: AlertStatus | None, limit: int, cursor: str | None
    ) -> Page[AlertRecord]:
        items = [
            a
            for (tid, _), a in self.alerts.items()
            if tid == tenant_id and (status is None or a.status is status)
        ]
        items.sort(key=lambda a: (a.created_at, a.id), reverse=True)
        if cursor is not None:
            pos_t, pos_id = decode_cursor(cursor, self._cursor_key)
            items = [a for a in items if (a.created_at, a.id) < (pos_t, pos_id)]
        has_more = len(items) > limit
        sliced = items[:limit]
        nxt = (
            encode_cursor(sliced[-1].created_at, sliced[-1].id, self._cursor_key)
            if has_more and sliced
            else None
        )
        return Page(items=sliced, next_cursor=nxt, has_more=has_more)

    async def dismiss_alert(
        self, *, actor: CaseActor, alert_id: UUID, reason: str, at: datetime
    ) -> AlertRecord:
        _ = (reason, at)
        a = self.alerts.get((actor.tenant_id, alert_id))
        if a is None:
            msg = "Alert not found"
            raise NotFoundError(msg)
        updated = AlertRecord(
            id=a.id,
            tenant_id=a.tenant_id,
            kind=a.kind,
            severity=a.severity,
            subject_account_id=a.subject_account_id,
            decision_id=a.decision_id,
            score=a.score,
            reason_codes=a.reason_codes,
            dedupe_key=a.dedupe_key,
            status=AlertStatus.DISMISSED,
            case_id=a.case_id,
            created_at=a.created_at,
        )
        self.alerts[(actor.tenant_id, alert_id)] = updated
        return updated

    async def list_cases(
        self, *, tenant_id: UUID, status: CaseStatus | None, limit: int, cursor: str | None
    ) -> Page[CaseRecord]:
        items = [
            c
            for (tid, _), c in self.cases.items()
            if tid == tenant_id and (status is None or c.status is status)
        ]
        items.sort(key=lambda c: (c.opened_at, c.id), reverse=True)
        if cursor is not None:
            pos_t, pos_id = decode_cursor(cursor, self._cursor_key)
            items = [c for c in items if (c.opened_at, c.id) < (pos_t, pos_id)]
        has_more = len(items) > limit
        sliced = items[:limit]
        nxt = (
            encode_cursor(sliced[-1].opened_at, sliced[-1].id, self._cursor_key)
            if has_more and sliced
            else None
        )
        return Page(items=sliced, next_cursor=nxt, has_more=has_more)

    async def get_case_detail(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> tuple[CaseRecord, list[AlertRecord], list[CaseNoteRecord], list[CaseEventRecord]] | None:
        c = self.cases.get((tenant_id, case_id))
        if c is None:
            return None
        alerts = [a for (tid, _), a in self.alerts.items() if tid == tenant_id and a.case_id == case_id]
        notes = list(self.notes.get((tenant_id, case_id), []))
        events = list(self.events.get((tenant_id, case_id), []))
        return c, alerts, notes, events

    async def assign_case(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        assignee_user_id: UUID,
        expected_version: int,
        at: datetime,
    ) -> CaseRecord:
        c = self.cases.get((actor.tenant_id, case_id))
        if c is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        ensure_case_open(c.status)
        if (actor.tenant_id, assignee_user_id) not in self.members:
            msg = "Assignee not found"
            raise NotFoundError(msg)
        if c.version != expected_version:
            msg = "Case version conflict"
            raise ConflictError(msg)
        nxt_status = CaseStatus.IN_REVIEW if c.status is CaseStatus.NEW else c.status
        upd = CaseRecord(
            id=c.id,
            tenant_id=c.tenant_id,
            case_number=c.case_number,
            kind=c.kind,
            status=nxt_status,
            priority=c.priority,
            assignee_user_id=assignee_user_id,
            subject_account_id=c.subject_account_id,
            opened_at=c.opened_at,
            sla_due_at=c.sla_due_at,
            closed_at=c.closed_at,
            closure_reason=c.closure_reason,
            version=c.version + 1,
        )
        self.cases[(actor.tenant_id, case_id)] = upd
        self.events.setdefault((actor.tenant_id, case_id), []).append(
            CaseEventRecord(
                id=new_id(),
                tenant_id=actor.tenant_id,
                case_id=case_id,
                event="case.assigned",
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                at=at,
                details={"assignee_user_id": str(assignee_user_id)},
            )
        )
        return upd

    async def add_case_note(
        self, *, actor: CaseActor, case_id: UUID, body: str, at: datetime
    ) -> CaseNoteRecord:
        if (actor.tenant_id, case_id) not in self.cases:
            msg = "Case not found"
            raise NotFoundError(msg)
        note = CaseNoteRecord(
            id=new_id(),
            tenant_id=actor.tenant_id,
            case_id=case_id,
            author_user_id=actor.user_id or actor.tenant_id,
            body=body,
            created_at=at,
        )
        self.notes.setdefault((actor.tenant_id, case_id), []).append(note)
        return note

    async def close_case(self, cmd: CloseCaseCmd) -> tuple[CaseRecord, bool]:
        actor = cmd.actor
        case_id = cmd.case_id
        target = validate_case_closure_status(cmd.closure_status)
        c = self.cases.get((actor.tenant_id, case_id))
        if c is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        ensure_case_open(c.status)
        if c.version != cmd.expected_version:
            msg = "Case version conflict"
            raise ConflictError(msg)
        str_sched = (
            c.kind is CaseKind.MULE_SUSPECT
            and target is CaseStatus.CLOSED_CONFIRMED
            and case_id not in self.ready_str_case_ids
        )
        if str_sched:
            self.str_check_jobs.append(case_id)
        upd = CaseRecord(
            id=c.id,
            tenant_id=c.tenant_id,
            case_number=c.case_number,
            kind=c.kind,
            status=target,
            priority=c.priority,
            assignee_user_id=c.assignee_user_id,
            subject_account_id=c.subject_account_id,
            opened_at=c.opened_at,
            sla_due_at=c.sla_due_at,
            closed_at=cmd.at,
            closure_reason=cmd.closure_reason,
            version=c.version + 1,
        )
        self.cases[(actor.tenant_id, case_id)] = upd
        self.outbox.append({"topic": "case.closed", "case_id": str(case_id), "status": target.value})
        return upd, str_sched

    async def get_alert(self, *, tenant_id: UUID, alert_id: UUID) -> AlertRecord | None:
        return self.alerts.get((tenant_id, alert_id))

    async def list_accounts(
        self,
        *,
        tenant_id: UUID,
        limit: int,
        cursor: str | None,
    ) -> Page[AccountDirectoryRecord]:
        rows = [a for (tid, _), a in self.accounts.items() if tid == tenant_id]
        rows.sort(key=lambda a: (a.opened_at, a.id), reverse=True)
        if cursor is not None:
            pos_t, pos_id = decode_cursor(cursor, self._cursor_key)
            rows = [a for a in rows if (a.opened_at, a.id) < (pos_t, pos_id)]
        has_more = len(rows) > limit
        items = rows[:limit]
        nxt = (
            encode_cursor(items[-1].opened_at, items[-1].id, self._cursor_key) if has_more and items else None
        )
        return Page(items=items, next_cursor=nxt, has_more=has_more)

    async def create_case(self, cmd: CreateCaseCmd) -> CaseRecord:
        actor = cmd.actor
        subject_account_id = cmd.subject_account_id
        if cmd.alert_id is not None:
            alert = self.alerts.get((actor.tenant_id, cmd.alert_id))
            if alert is None:
                msg = "Alert not found"
                raise NotFoundError(msg)
            if alert.case_id is not None:
                msg = "Alert is already linked to a case"
                raise ConflictError(msg)
            if alert.status is AlertStatus.DISMISSED:
                msg = "Dismissed alert cannot be promoted to a case"
                raise ConflictError(msg)
            if subject_account_id is None:
                subject_account_id = alert.subject_account_id

        seq = self.case_seq.get(actor.tenant_id, 0) + 1
        self.case_seq[actor.tenant_id] = seq
        cid = new_id()
        rec = CaseRecord(
            id=cid,
            tenant_id=actor.tenant_id,
            case_number=f"CASE-{seq:06d}",
            kind=cmd.kind,
            status=CaseStatus.NEW,
            priority=cmd.priority,
            assignee_user_id=None,
            subject_account_id=subject_account_id,
            opened_at=cmd.at,
            sla_due_at=case_sla_due(priority=cmd.priority, opened_at=cmd.at),
            closed_at=None,
            closure_reason=None,
            version=1,
        )
        self.cases[(actor.tenant_id, cid)] = rec
        self.notes[(actor.tenant_id, cid)] = []
        self.events[(actor.tenant_id, cid)] = [
            CaseEventRecord(
                id=new_id(),
                tenant_id=actor.tenant_id,
                case_id=cid,
                event="case.opened",
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                at=cmd.at,
                details={
                    "kind": cmd.kind.value,
                    "priority": cmd.priority,
                    "alert_id": str(cmd.alert_id) if cmd.alert_id else None,
                },
            )
        ]
        if cmd.alert_id is not None:
            old = self.alerts[(actor.tenant_id, cmd.alert_id)]
            self.alerts[(actor.tenant_id, cmd.alert_id)] = AlertRecord(
                id=old.id,
                tenant_id=old.tenant_id,
                kind=old.kind,
                severity=old.severity,
                subject_account_id=old.subject_account_id,
                decision_id=old.decision_id,
                score=old.score,
                reason_codes=old.reason_codes,
                dedupe_key=old.dedupe_key,
                status=AlertStatus.LINKED,
                case_id=cid,
                created_at=old.created_at,
            )
        if cmd.initial_note:
            self.notes[(actor.tenant_id, cid)].append(
                CaseNoteRecord(
                    id=new_id(),
                    tenant_id=actor.tenant_id,
                    case_id=cid,
                    author_user_id=actor.user_id or actor.tenant_id,
                    body=cmd.initial_note,
                    created_at=cmd.at,
                )
            )
        self.outbox.append({"topic": "case.opened", "case_id": str(cid), "case_number": rec.case_number})
        return rec
