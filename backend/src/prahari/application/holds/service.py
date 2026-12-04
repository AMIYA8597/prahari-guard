"""Application use cases orchestrating the RBI Draft SOP hold engine."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from prahari.core.clock import Clock
from prahari.core.errors import NotFoundError
from prahari.core.pagination import Page
from prahari.domain.enums import (
    ExplanationChannel,
    HoldBasis,
    HoldScope,
    HoldState,
)
from prahari.ports.holds import (
    ApplyLeaInstructionCmd,
    ApproveHoldCmd,
    DecideHoldCmd,
    HoldActor,
    HoldEventRecord,
    HoldRecord,
    HoldsRepository,
    NoticeRecord,
    ProposeHoldCmd,
    RecordExplanationCmd,
    RejectHoldCmd,
    SopBreachRecord,
    SopMisReport,
)


@dataclass(frozen=True, slots=True)
class ProposeHoldInput:
    """Application input for proposing a temporary debit hold."""

    account_id: UUID
    scope: HoldScope
    amount_paise: int | None
    basis: HoldBasis
    linked_txn_refs: tuple[str, ...]
    reason_codes: tuple[str, ...]
    justification: str | None
    case_id: UUID | None


class HoldService:
    """Coordinates SOP hold proposals, approvals, notices, explanations, decisions, and MIS."""

    def __init__(self, *, repo: HoldsRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def propose_hold(self, *, actor: HoldActor, body: ProposeHoldInput) -> HoldRecord:
        return await self.repo.propose_hold(
            ProposeHoldCmd(
                actor=actor,
                account_id=body.account_id,
                scope=body.scope,
                amount_paise=body.amount_paise,
                basis=body.basis,
                linked_txn_refs=body.linked_txn_refs,
                reason_codes=body.reason_codes,
                justification=body.justification,
                case_id=body.case_id,
                at=self.clock.now(),
            )
        )

    async def approve_hold(
        self, *, actor: HoldActor, hold_id: UUID, version: int
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        return await self.repo.approve_hold(
            ApproveHoldCmd(actor=actor, hold_id=hold_id, expected_version=version, at=self.clock.now())
        )

    async def second_approve_hold(
        self, *, actor: HoldActor, hold_id: UUID, version: int
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        return await self.repo.second_approve_hold(
            ApproveHoldCmd(actor=actor, hold_id=hold_id, expected_version=version, at=self.clock.now())
        )

    async def reject_hold(self, *, actor: HoldActor, hold_id: UUID, reason: str, version: int) -> HoldRecord:
        return await self.repo.reject_hold(
            RejectHoldCmd(
                actor=actor,
                hold_id=hold_id,
                reason=reason,
                expected_version=version,
                at=self.clock.now(),
            )
        )

    async def record_explanation(
        self,
        *,
        actor: HoldActor,
        hold_id: UUID,
        channel: ExplanationChannel,
        text: str,
        document_refs: tuple[str, ...],
    ) -> tuple[HoldRecord, bool]:
        return await self.repo.record_explanation(
            RecordExplanationCmd(
                actor=actor,
                hold_id=hold_id,
                channel=channel,
                text=text,
                document_refs=document_refs,
                at=self.clock.now(),
            )
        )

    async def decide_hold(self, cmd: DecideHoldCmd) -> tuple[HoldRecord, list[NoticeRecord]]:
        return await self.repo.decide_hold(cmd)

    async def apply_lea_instruction(
        self, cmd: ApplyLeaInstructionCmd
    ) -> tuple[HoldRecord, list[NoticeRecord]]:
        return await self.repo.apply_lea_instruction(cmd)

    async def get_hold(self, *, tenant_id: UUID, hold_id: UUID) -> HoldRecord:
        rec = await self.repo.get_hold(tenant_id=tenant_id, hold_id=hold_id)
        if rec is None:
            msg = "Hold not found"
            raise NotFoundError(msg)
        return rec

    async def list_holds(
        self,
        *,
        tenant_id: UUID,
        state: HoldState | None,
        limit: int,
        cursor: str | None,
    ) -> Page[HoldRecord]:
        return await self.repo.list_holds(tenant_id=tenant_id, state=state, limit=limit, cursor=cursor)

    async def get_timeline(self, *, tenant_id: UUID, hold_id: UUID) -> list[HoldEventRecord]:
        return await self.repo.get_hold_timeline(tenant_id=tenant_id, hold_id=hold_id)

    async def list_customer_notices(self, *, tenant_id: UUID, customer_ref: str) -> list[NoticeRecord]:
        return await self.repo.list_customer_notices(tenant_id=tenant_id, customer_ref=customer_ref)

    async def get_sop_mis(self, *, tenant_id: UUID) -> SopMisReport:
        return await self.repo.get_sop_mis(tenant_id=tenant_id, as_of=self.clock.now())

    async def list_sop_breaches(
        self, *, tenant_id: UUID, limit: int, cursor: str | None
    ) -> Page[SopBreachRecord]:
        return await self.repo.list_sop_breaches(tenant_id=tenant_id, limit=limit, cursor=cursor)
