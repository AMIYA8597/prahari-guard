"""Mule monitoring evaluation and analyst case management services."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from prahari.adapters.models.yaml_loader import load_baseline_mule_model
from prahari.core.clock import Clock
from prahari.core.errors import NotFoundError
from prahari.core.pagination import Page
from prahari.domain.enums import AlertStatus, CaseKind, CaseStatus
from prahari.domain.scoring import MuleRiskModel
from prahari.ports.cases import (
    AccountDirectoryRecord,
    AlertRecord,
    CaseActor,
    CaseEventRecord,
    CaseNoteRecord,
    CaseRecord,
    CasesRepository,
    CloseCaseCmd,
    CreateCaseCmd,
    MuleProfileRecord,
    UpsertMuleEvalCmd,
)
from prahari.ports.feature_store import FeatureStore


@dataclass(frozen=True, slots=True)
class CreateCaseInput:
    """Application input for creating an analyst case manually or from an alert."""

    kind: CaseKind
    priority: int
    subject_account_id: UUID | None = None
    alert_id: UUID | None = None
    initial_note: str | None = None


class MuleMonitorService:
    """Computes account mule features, scores via BaselineMuleModel, and raises alerts/cases."""

    def __init__(
        self,
        *,
        feature_store: FeatureStore,
        cases_repo: CasesRepository,
        clock: Clock,
        mule_model: MuleRiskModel | None = None,
    ) -> None:
        self.feature_store = feature_store
        self.cases_repo = cases_repo
        self.clock = clock
        self._model = mule_model or load_baseline_mule_model()

    async def evaluate_account(self, *, tenant_id: UUID, account_id: UUID) -> MuleProfileRecord:
        """Recompute account mule features/score and persist alert/case updates."""
        now = self.clock.now()
        vec = await self.feature_store.compute_mule_features(
            tenant_id=tenant_id,
            account_id=account_id,
            now=now,
        )
        score_res = self._model.score(vec)
        return await self.cases_repo.upsert_mule_evaluation(
            UpsertMuleEvalCmd(
                tenant_id=tenant_id,
                account_id=account_id,
                features=vec,
                score_result=score_res,
                evaluated_at=now,
            )
        )


class CaseManagementService:
    """Alert triage and case lifecycle orchestration."""

    def __init__(self, *, repo: CasesRepository, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock

    async def get_mule_profile(self, *, tenant_id: UUID, account_id: UUID) -> MuleProfileRecord:
        prof = await self.repo.get_mule_profile(tenant_id=tenant_id, account_id=account_id)
        if prof is None:
            msg = "Mule profile not found"
            raise NotFoundError(msg)
        return prof

    async def list_alerts(
        self,
        *,
        tenant_id: UUID,
        status: AlertStatus | None,
        limit: int,
        cursor: str | None,
    ) -> Page[AlertRecord]:
        return await self.repo.list_alerts(tenant_id=tenant_id, status=status, limit=limit, cursor=cursor)

    async def get_alert(self, *, tenant_id: UUID, alert_id: UUID) -> AlertRecord:
        alert = await self.repo.get_alert(tenant_id=tenant_id, alert_id=alert_id)
        if alert is None:
            msg = "Alert not found"
            raise NotFoundError(msg)
        return alert

    async def list_accounts(
        self,
        *,
        tenant_id: UUID,
        limit: int,
        cursor: str | None,
    ) -> Page[AccountDirectoryRecord]:
        return await self.repo.list_accounts(tenant_id=tenant_id, limit=limit, cursor=cursor)

    async def create_case(self, *, actor: CaseActor, payload: CreateCaseInput) -> CaseRecord:
        return await self.repo.create_case(
            CreateCaseCmd(
                actor=actor,
                kind=payload.kind,
                priority=payload.priority,
                subject_account_id=payload.subject_account_id,
                alert_id=payload.alert_id,
                initial_note=payload.initial_note,
                at=self.clock.now(),
            )
        )

    async def dismiss_alert(self, *, actor: CaseActor, alert_id: UUID, reason: str) -> AlertRecord:
        return await self.repo.dismiss_alert(
            actor=actor,
            alert_id=alert_id,
            reason=reason,
            at=self.clock.now(),
        )

    async def list_cases(
        self,
        *,
        tenant_id: UUID,
        status: CaseStatus | None,
        limit: int,
        cursor: str | None,
    ) -> Page[CaseRecord]:
        return await self.repo.list_cases(tenant_id=tenant_id, status=status, limit=limit, cursor=cursor)

    async def get_case_detail(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
    ) -> tuple[CaseRecord, list[AlertRecord], list[CaseNoteRecord], list[CaseEventRecord]]:
        detail = await self.repo.get_case_detail(tenant_id=tenant_id, case_id=case_id)
        if detail is None:
            msg = "Case not found"
            raise NotFoundError(msg)
        return detail

    async def assign_case(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        assignee_user_id: UUID,
        version: int,
    ) -> CaseRecord:
        return await self.repo.assign_case(
            actor=actor,
            case_id=case_id,
            assignee_user_id=assignee_user_id,
            expected_version=version,
            at=self.clock.now(),
        )

    async def add_note(self, *, actor: CaseActor, case_id: UUID, body: str) -> CaseNoteRecord:
        return await self.repo.add_case_note(
            actor=actor,
            case_id=case_id,
            body=body,
            at=self.clock.now(),
        )

    async def close_case(
        self,
        *,
        actor: CaseActor,
        case_id: UUID,
        status: CaseStatus,
        reason: str,
        version: int,
    ) -> tuple[CaseRecord, bool]:
        return await self.repo.close_case(
            CloseCaseCmd(
                actor=actor,
                case_id=case_id,
                closure_status=status,
                closure_reason=reason,
                expected_version=version,
                at=self.clock.now(),
            )
        )
