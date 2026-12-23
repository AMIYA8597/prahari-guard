"""Self-contained FastAPI E2E harness using real PRAHARI app + deterministic in-memory repositories."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jwt as pyjwt
import uvicorn
from pydantic import SecretStr

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "backend" / "src"))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore  # noqa: E402
from tests.factories.cases_fakes import InMemoryCasesRepository  # noqa: E402
from tests.factories.consortium_fakes import InMemoryConsortiumRepository  # noqa: E402
from tests.factories.dashboard_fakes import InMemoryDashboardRepository  # noqa: E402
from tests.factories.holds_fakes import FakeAccountMeta, InMemoryHoldsRepository  # noqa: E402
from tests.factories.investigator_fakes import InMemoryInvestigatorRepository  # noqa: E402
from tests.factories.payments_fakes import InMemoryPaymentsRepository  # noqa: E402
from tests.factories.trace_fakes import InMemoryTraceRepository  # noqa: E402

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter  # noqa: E402
from prahari.adapters.auth.token_revocation import InMemoryTokenRevocationStore  # noqa: E402
from prahari.adapters.features.memory import InMemoryFeatureStore  # noqa: E402
from prahari.adapters.storage.local_evidence import LocalQuarantinedEvidenceStore  # noqa: E402
from prahari.api.security import JwksVerifier  # noqa: E402
from prahari.core.clock import MutableClock  # noqa: E402
from prahari.core.crypto import AesGcmKeyring, ConsortiumHasher  # noqa: E402
from prahari.domain.enums import (  # noqa: E402
    AccountStatus,
    AccountType,
    ActorType,
    ConsortiumLinkType,
    ConsortiumSignal,
    DecisionAction,
    DraftKind,
    HoldBasis,
    HoldScope,
    IdentifierType,
    Language,
    PaymentRail,
    PaymentState,
    Role,
    TenantKind,
    TraceStrategy,
    TxnDirection,
)
from prahari.domain.evidence import EvidenceQuarantineStatus  # noqa: E402
from prahari.domain.features.schema import MuleFeatureVector  # noqa: E402
from prahari.domain.investigator import DraftClaim  # noqa: E402
from prahari.domain.scoring import ModelScoreResult  # noqa: E402
from prahari.main import create_app  # noqa: E402
from prahari.ports.cases import AccountDirectoryRecord, UpsertMuleEvalCmd  # noqa: E402
from prahari.ports.consortium import ConsortiumActor, LinkInput, ShareSignalCmd  # noqa: E402
from prahari.ports.evidence import (  # noqa: E402
    EvidenceAuditActor,
    EvidenceFileRecord,
    EvidenceScanUpdate,
    MalwareScanResult,
)
from prahari.ports.holds import HoldActor, ProposeHoldCmd  # noqa: E402
from prahari.ports.investigator import CreateDraftCmd, InvestigatorActor  # noqa: E402
from prahari.ports.payments import PaymentDecisionRecord, PaymentEventRecord  # noqa: E402
from prahari.ports.trace import CreateComplaintCmd, TraceActor  # noqa: E402
from prahari.settings import Settings  # noqa: E402

_HS_SECRET = "e2e-test-hs256-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret

TENANT_PRBA = UUID("01930000-0000-7000-8000-000000000011")
TENANT_PRBB = UUID("01930000-0000-7000-8000-000000000012")
TENANT_HUB = UUID("01930000-0000-7000-8000-000000000002")

USER_ANALYST_A = UUID("01930000-0000-7000-8000-000000000101")
USER_NODAL_A = UUID("01930000-0000-7000-8000-000000000102")
USER_COMPLIANCE_A = UUID("01930000-0000-7000-8000-000000000103")
USER_ADMIN_A = UUID("01930000-0000-7000-8000-000000000104")
USER_ANALYST_B = UUID("01930000-0000-7000-8000-000000000201")
USER_CONSORTIUM = UUID("01930000-0000-7000-8000-000000000301")

ACCT_A_MULE = UUID("01930000-0000-7000-8000-000000001001")
ACCT_A_VICTIM = UUID("01930000-0000-7000-8000-000000001002")
ACCT_A_HOP2 = UUID("01930000-0000-7000-8000-000000001003")
ACCT_B_ISOLATED = UUID("01930000-0000-7000-8000-000000002001")

DECISION_A_1 = UUID("01930000-0000-7000-8000-000000003001")
HOLD_B_ISOLATED = UUID("01930000-0000-7000-8000-000000004002")


def _b64_key(fill: int) -> str:
    return base64.b64encode(bytes([fill]) * 32).decode("ascii")


class _E2ECleanScanner:
    async def scan_bytes(self, *, filename: str, mime_type: str, payload: bytes) -> MalwareScanResult:
        del filename, mime_type
        clean = b"EICAR" not in payload
        return MalwareScanResult(
            available=True,
            clean=clean,
            engine="e2e-clean-scanner",
            verdict="CLEAN" if clean else "EICAR_TEST_SIGNATURE",
        )


class _E2EEvidenceRepository:
    def __init__(self, cases_repo: InMemoryCasesRepository) -> None:
        self._cases_repo = cases_repo
        self._files: dict[tuple[UUID, UUID], EvidenceFileRecord] = {}

    async def case_exists_for_tenant(self, tenant_id: UUID, case_id: UUID) -> bool:
        return (tenant_id, case_id) in self._cases_repo.cases

    async def create_record(
        self,
        record: EvidenceFileRecord,
        *,
        audit_actor: EvidenceAuditActor,
    ) -> EvidenceFileRecord:
        del audit_actor
        self._files[(record.tenant_id, record.id)] = record
        return record

    async def get_record(self, tenant_id: UUID, file_id: UUID) -> EvidenceFileRecord | None:
        return self._files.get((tenant_id, file_id))

    async def list_for_case(self, tenant_id: UUID, case_id: UUID) -> list[EvidenceFileRecord]:
        return [r for r in self._files.values() if r.tenant_id == tenant_id and r.case_id == case_id]

    async def update_scan_status(self, update_data: EvidenceScanUpdate) -> EvidenceFileRecord:
        cur = self._files[(update_data.tenant_id, update_data.file_id)]
        upd = EvidenceFileRecord(
            id=cur.id,
            tenant_id=cur.tenant_id,
            case_id=cur.case_id,
            original_filename=cur.original_filename,
            sanitized_filename=cur.sanitized_filename,
            declared_content_type=cur.declared_content_type,
            detected_mime_type=cur.detected_mime_type,
            size_bytes=cur.size_bytes,
            sha256_hex=cur.sha256_hex,
            storage_key=update_data.storage_key,
            quarantine_status=update_data.status,
            scan_engine=update_data.scan_engine,
            scan_verdict=update_data.scan_verdict,
            rejection_reason=update_data.rejection_reason,
            uploaded_by=cur.uploaded_by,
            uploaded_at=cur.uploaded_at,
            scanned_at=update_data.scanned_at,
            reviewed_by=update_data.reviewed_by,
            reviewed_at=update_data.reviewed_at,
        )
        self._files[(cur.tenant_id, cur.id)] = upd
        return upd


def _mint_jwt(user_id: UUID, settings: Settings, now: datetime) -> str:
    return str(
        pyjwt.encode(
            {
                "sub": str(user_id),
                "aud": settings.SUPABASE_JWT_AUDIENCE,
                "iss": settings.effective_jwt_issuer,
                "jti": str(uuid4()),
                "iat": int(now.timestamp()) - 60,
                "nbf": int(now.timestamp()) - 60,
                "exp": int(now.timestamp()) + 86400,
            },
            _HS_SECRET,
            algorithm="HS256",
        )
    )


async def _build_app() -> Any:
    now = datetime.now(UTC)
    clock = MutableClock(now)
    settings = Settings(
        ENV="demo",
        LOG_LEVEL="WARNING",
        CORS_ALLOWED_ORIGINS="http://localhost:3010,http://127.0.0.1:3010,http://localhost:3000",
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_PREAUTH_PER_SEC=5000,
        RATE_LIMIT_DEFAULT_PER_SEC=5000,
        RATE_LIMIT_SCORE_PER_SEC=5000,
        PII_ENCRYPTION_KEYS=SecretStr(json.dumps({"k1": _b64_key(1)})),
        PII_ACTIVE_KID="k1",
        BLIND_INDEX_KEY=SecretStr(_b64_key(3)),
        CONSORTIUM_HMAC_KEYS=SecretStr(json.dumps({"c1": _b64_key(4)})),
        CONSORTIUM_ACTIVE_KID="c1",
        API_KEY_PEPPER=SecretStr(_b64_key(6)),
        CURSOR_SIGNING_KEY=SecretStr(_b64_key(7)),
        TICK_SECRET=SecretStr(_b64_key(8)),
        METRICS_TOKEN=SecretStr("e2e_metrics_token_value_12345"),
        RUN_INPROCESS_WORKER=False,
    )

    auth_repo = FakeAuthRepository()
    auth_repo.register_tenant(TENANT_PRBA, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(TENANT_PRBB, "PRBB", TenantKind.BANK)
    auth_repo.register_tenant(TENANT_HUB, "PRHUB", TenantKind.CONSORTIUM_HUB)

    auth_repo.memberships[(TENANT_PRBA, USER_ANALYST_A, Role.ANALYST)] = ("Aarav Analyst (PRBA)", True)
    auth_repo.memberships[(TENANT_PRBA, USER_NODAL_A, Role.NODAL_OFFICER)] = ("Meera Nodal (PRBA)", True)
    auth_repo.memberships[(TENANT_PRBA, USER_COMPLIANCE_A, Role.COMPLIANCE_OFFICER)] = (
        "Kabir Compliance (PRBA)",
        True,
    )
    auth_repo.memberships[(TENANT_PRBA, USER_ADMIN_A, Role.BANK_ADMIN)] = ("Rohan Admin (PRBA)", True)
    auth_repo.memberships[(TENANT_PRBB, USER_ANALYST_B, Role.ANALYST)] = ("Priya Analyst (PRBB)", True)
    auth_repo.memberships[(TENANT_HUB, USER_CONSORTIUM, Role.CONSORTIUM_OPERATOR)] = ("Hub Operator", True)

    feat_store = InMemoryFeatureStore()
    payments_repo = InMemoryPaymentsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    cases_repo = InMemoryCasesRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    holds_repo = InMemoryHoldsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    trace_repo = InMemoryTraceRepository()
    consortium_repo = InMemoryConsortiumRepository()
    investigator_repo = InMemoryInvestigatorRepository()

    # Seed Payment Decision in PRBA
    cust_victim_id, _ = payments_repo.seed_customer_account(
        tenant_id=TENANT_PRBA,
        external_ref="CIF-PRBA-000001",
        account_bidx=b"\x01" * 32,
        meta={"account_id": ACCT_A_VICTIM},
    )
    dec = PaymentDecisionRecord(
        id=DECISION_A_1,
        tenant_id=TENANT_PRBA,
        created_at=now - timedelta(minutes=25),
        txn_ref="PRBA-UPI-20261205-0001",
        payer_account_id=ACCT_A_VICTIM,
        payer_customer_id=cust_victim_id,
        payee_bidx=b"\x02" * 32,
        payee_net_id=None,
        amount_paise=48_000_000,
        rail=PaymentRail.UPI,
        action=DecisionAction.HOLD_FOR_REVIEW,
        obligations=("HOLD_FOR_REVIEW", "WARN"),
        delay_seconds=3600,
        reason_codes=("ON_ACTIVE_CALL", "LIQUIDITY_EVENT_72H", "AMOUNT_SPIKE", "FIRST_TIME_PAYEE"),
        payer_score=0.8842,
        payee_score=0.8120,
        payer_model="payer-lgbm-v1",
        payee_model="mule-hybrid-v1",
        policy_version="2026.12.0",
        policy_hash="e2e-policy-hash",
        feature_schema_version="fs-1",
        feature_snapshot={"out_count_1h": 1},
        degraded=False,
        server_latency_ms=4.2,
        state=PaymentState.UNDER_REVIEW,
        state_changed_at=now - timedelta(minutes=25),
        release_at=None,
        confirm_expires_at=None,
        next_deadline_at=now + timedelta(minutes=35),
        version=1,
    )
    payments_repo.decisions[(TENANT_PRBA, DECISION_A_1)] = dec
    payments_repo.events[(TENANT_PRBA, DECISION_A_1)] = [
        PaymentEventRecord(
            id=UUID("01930000-0000-7000-8000-000000003101"),
            tenant_id=TENANT_PRBA,
            decision_id=DECISION_A_1,
            from_state=None,
            to_state=PaymentState.UNDER_REVIEW,
            event="SCORED_HOLD_FOR_REVIEW",
            actor_type=ActorType.SYSTEM,
            actor_id="policy-engine",
            effective_at=now - timedelta(minutes=25),
            recorded_at=now - timedelta(minutes=25),
            details={"policy_version": "2026.12.0"},
        )
    ]

    # Seed Mule Profile + Alert + Case in PRBA and isolated Case in PRBB
    prof_a = await cases_repo.upsert_mule_evaluation(
        UpsertMuleEvalCmd(
            tenant_id=TENANT_PRBA,
            account_id=ACCT_A_MULE,
            features=MuleFeatureVector(
                account_age_days=14,
                credits_24h_count=9,
                credits_24h_paise=48_000_000,
                distinct_payers_24h=7,
                distinct_payer_banks_24h=4,
                pass_through_ratio_1h=0.92,
                median_dwell_minutes=6.5,
                credits_30d_paise=55_000_000,
                declared_ratio_30d=4.8,
                dormant_reactivated=True,
                new_device_before_burst=True,
            ),
            score_result=ModelScoreResult(
                score=0.91,
                band="HIGH",
                model_label="mule-hybrid-v1",
                top_reasons=("HIGH_PASS_THROUGH", "FAN_IN_BURST", "DORMANT_REACTIVATED"),
                fired_indicators=("HIGH_PASS_THROUGH", "FAN_IN_BURST"),
            ),
            evaluated_at=now - timedelta(minutes=20),
        )
    )
    case_a = next(c for (tid, _), c in cases_repo.cases.items() if tid == TENANT_PRBA)
    alert_a = next(a for (tid, _), a in cases_repo.alerts.items() if tid == TENANT_PRBA)
    # Link payment decision to alert_a for rich Journey A detail
    cases_repo.alerts[(TENANT_PRBA, alert_a.id)] = type(alert_a)(
        id=alert_a.id,
        tenant_id=alert_a.tenant_id,
        kind=alert_a.kind,
        severity=alert_a.severity,
        subject_account_id=alert_a.subject_account_id,
        decision_id=DECISION_A_1,
        score=alert_a.score,
        reason_codes=alert_a.reason_codes,
        dedupe_key=alert_a.dedupe_key,
        status=alert_a.status,
        case_id=alert_a.case_id,
        created_at=alert_a.created_at,
    )

    await cases_repo.upsert_mule_evaluation(
        UpsertMuleEvalCmd(
            tenant_id=TENANT_PRBB,
            account_id=ACCT_B_ISOLATED,
            features=MuleFeatureVector(
                account_age_days=10,
                credits_24h_count=5,
                credits_24h_paise=12_000_000,
                distinct_payers_24h=5,
                distinct_payer_banks_24h=3,
                pass_through_ratio_1h=0.88,
                median_dwell_minutes=8.0,
                credits_30d_paise=12_000_000,
                declared_ratio_30d=2.5,
                dormant_reactivated=False,
                new_device_before_burst=True,
            ),
            score_result=ModelScoreResult(
                score=0.86,
                band="HIGH",
                model_label="mule-hybrid-v1",
                top_reasons=("HIGH_PASS_THROUGH",),
                fired_indicators=("HIGH_PASS_THROUGH",),
            ),
            evaluated_at=now - timedelta(minutes=15),
        )
    )
    case_b = next(c for (tid, _), c in cases_repo.cases.items() if tid == TENANT_PRBB)

    # Seed Graph & Golden-Hour Trace in PRBA
    trace_repo.seed_customer(TENANT_PRBA, "CIF-PRBA-000001", cust_victim_id)
    trace_repo.seed_account(
        tenant_id=TENANT_PRBA, account_id=ACCT_A_VICTIM, bank_code="PRBA", balance_paise=10_000_000
    )
    trace_repo.seed_account(
        tenant_id=TENANT_PRBA, account_id=ACCT_A_MULE, bank_code="PRBA", balance_paise=32_000_000
    )
    trace_repo.seed_account(
        tenant_id=TENANT_PRBA, account_id=ACCT_A_HOP2, bank_code="PRBA", balance_paise=16_000_000
    )
    trace_repo.seed_txn(
        tenant_id=TENANT_PRBA,
        account_id=ACCT_A_VICTIM,
        direction=TxnDirection.DEBIT,
        amount_paise=48_000_000,
        occurred_at=now - timedelta(minutes=30),
        rrn="612345000001",
        rail=PaymentRail.UPI,
    )
    t_credit_mule = trace_repo.seed_txn(
        tenant_id=TENANT_PRBA,
        account_id=ACCT_A_MULE,
        direction=TxnDirection.CREDIT,
        amount_paise=48_000_000,
        occurred_at=now - timedelta(minutes=30),
        rrn="612345000001",
        rail=PaymentRail.UPI,
    )
    trace_repo.seed_txn(
        tenant_id=TENANT_PRBA,
        account_id=ACCT_A_MULE,
        direction=TxnDirection.DEBIT,
        amount_paise=16_000_000,
        occurred_at=now - timedelta(minutes=18),
        rrn="612345000002",
        rail=PaymentRail.IMPS,
        balance_after_paise=32_000_000,
    )
    trace_repo.seed_txn(
        tenant_id=TENANT_PRBA,
        account_id=ACCT_A_HOP2,
        direction=TxnDirection.CREDIT,
        amount_paise=16_000_000,
        occurred_at=now - timedelta(minutes=18),
        rrn="612345000002",
        rail=PaymentRail.IMPS,
        balance_after_paise=16_000_000,
    )
    _, seeded_trace = await trace_repo.create_complaint(
        CreateComplaintCmd(
            actor=TraceActor(
                tenant_id=TENANT_PRBA,
                actor_type=ActorType.USER,
                actor_id=str(USER_ANALYST_A),
                user_id=USER_ANALYST_A,
            ),
            complaint_ref="NCRP-E2E-001",
            customer_ref="CIF-PRBA-000001",
            reported_at=now - timedelta(minutes=10),
            txn_rrns=("612345000001",),
            total_amount_paise=48_000_000,
            narrative="Synthetic digital-arrest coercion complaint",
            strategy=TraceStrategy.HAIRCUT,
            now=now - timedelta(minutes=10),
        )
    )
    await trace_repo.execute_trace(trace_id=seeded_trace.id, now=now - timedelta(minutes=9))

    # Seed Hold in PRBA (proposed by Analyst A -> Nodal A can approve) and PRBB (isolated)
    holds_repo.register_account(
        FakeAccountMeta(
            tenant_id=TENANT_PRBA,
            account_id=ACCT_A_MULE,
            customer_id=cust_victim_id,
            customer_ref="CIF-PRBA-MULE",
            account_number="990000001001",
            account_type=AccountType.INDIVIDUAL,
            status=AccountStatus.ACTIVE,
            balance_paise=32_000_000,
        )
    )
    hold_a = await holds_repo.propose_hold(
        ProposeHoldCmd(
            actor=HoldActor(
                tenant_id=TENANT_PRBA,
                actor_type=ActorType.USER,
                actor_id=f"user:{USER_ANALYST_A}",
                user_id=USER_ANALYST_A,
                roles=frozenset({Role.ANALYST}),
            ),
            account_id=ACCT_A_MULE,
            scope=HoldScope.AMOUNT,
            amount_paise=16_000_000,
            basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
            linked_txn_refs=("612345000001",),
            reason_codes=("HIGH_PASS_THROUGH",),
            justification="Golden-hour trace recovery proposal",
            case_id=case_a.id,
            at=now - timedelta(minutes=8),
        )
    )
    holds_repo.register_account(
        FakeAccountMeta(
            tenant_id=TENANT_PRBB,
            account_id=ACCT_B_ISOLATED,
            customer_id=UUID("01930000-0000-7000-8000-000000002099"),
            customer_ref="CIF-PRBB-MULE",
            account_number="990000002001",
            account_type=AccountType.INDIVIDUAL,
            status=AccountStatus.ACTIVE,
            balance_paise=12_000_000,
        )
    )
    hold_b = await holds_repo.propose_hold(
        ProposeHoldCmd(
            actor=HoldActor(
                tenant_id=TENANT_PRBB,
                actor_type=ActorType.USER,
                actor_id=f"user:{USER_ANALYST_B}",
                user_id=USER_ANALYST_B,
                roles=frozenset({Role.ANALYST}),
            ),
            account_id=ACCT_B_ISOLATED,
            scope=HoldScope.AMOUNT,
            amount_paise=5_000_000,
            basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
            linked_txn_refs=(),
            reason_codes=("HIGH_PASS_THROUGH",),
            justification="PRBB isolated hold",
            case_id=case_b.id,
            at=now - timedelta(minutes=7),
        )
    )

    # Seed Evidence Bundle + AI Draft + Audit entries in InvestigatorRepo
    ev_ids = investigator_repo.seed_case_bundle(
        tenant_id=TENANT_PRBA,
        case_id=case_a.id,
        case_number=case_a.case_number,
        alert_id=alert_a.id,
        txn_id=t_credit_mule,
        hold_id=hold_a.id,
    )
    draft_a = await investigator_repo.create_draft(
        CreateDraftCmd(
            actor=InvestigatorActor(
                tenant_id=TENANT_PRBA,
                tenant_code="PRBA",
                actor_type=ActorType.AGENT,
                actor_id="prahari-langgraph-investigator",
                user_id=None,
            ),
            case_id=case_a.id,
            kind=DraftKind.CASE_NARRATIVE,
            language=Language.EN,
            model="prahari-grounded-investigator-v1",
            prompt_version="inv-prompt-v1",
            body=f"[DRAFT — NON-BINDING] Case {case_a.case_number} summary citing {ev_ids['txn']} and {ev_ids['alert']}.",
            claims=(
                DraftClaim(text="Observed suspicious credit burst.", evidence_ids=(ev_ids["txn"],)),
                DraftClaim(text="Alert triggered on mule features.", evidence_ids=(ev_ids["alert"],)),
            ),
            now=now - timedelta(minutes=5),
        )
    )
    investigator_repo.append_audit(
        tenant_id=TENANT_PRBA,
        at=now - timedelta(minutes=5),
        actor=InvestigatorActor(
            tenant_id=TENANT_PRBA,
            tenant_code="PRBA",
            actor_type=ActorType.USER,
            actor_id=f"user:{USER_ANALYST_A}",
            user_id=USER_ANALYST_A,
        ),
        action="hold.proposed",
        entity_type="hold",
        entity_id=str(hold_a.id),
        payload={"scope": "AMOUNT", "amount_paise": 16_000_000},
    )

    # Seed Consortium cluster
    hasher = ConsortiumHasher(keys={"c1": b"\x04" * 32}, active_kid="c1")
    _, nid1 = hasher.net_id(IdentifierType.VPA, "mule1@prba")
    _, nid2 = hasher.net_id(IdentifierType.VPA, "mule2@prbb")
    await consortium_repo.share_signal(
        ShareSignalCmd(
            actor=ConsortiumActor(
                tenant_id=TENANT_PRBA, actor_type=ActorType.API_CLIENT, actor_id="cli-a", user_id=None
            ),
            key_id="c1",
            net_id=nid1,
            id_type=IdentifierType.VPA,
            signal=ConsortiumSignal.MULE_CONFIRMED,
            score=Decimal("0.92"),
            evidence_ref=str(case_a.id),
            links=(
                LinkInput(
                    net_id_a=nid1,
                    net_id_b=nid2,
                    link_type=ConsortiumLinkType.SHARED_DEVICE,
                    weight=Decimal("1.0"),
                ),
            ),
            now=now - timedelta(minutes=4),
        )
    )
    await consortium_repo.share_signal(
        ShareSignalCmd(
            actor=ConsortiumActor(
                tenant_id=TENANT_PRBB, actor_type=ActorType.API_CLIENT, actor_id="cli-b", user_id=None
            ),
            key_id="c1",
            net_id=nid2,
            id_type=IdentifierType.VPA,
            signal=ConsortiumSignal.MULE_CONFIRMED,
            score=Decimal("0.89"),
            evidence_ref=str(case_b.id),
            links=(),
            now=now - timedelta(minutes=3),
        )
    )
    await consortium_repo.recompute_clusters(now=now - timedelta(minutes=2))

    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.token_revocation_store = InMemoryTokenRevocationStore()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
    app.state.feature_store = feat_store
    app.state.payments_repo = payments_repo
    app.state.cases_repo = cases_repo
    app.state.holds_repo = holds_repo
    app.state.trace_repo = trace_repo
    app.state.consortium_repo = consortium_repo
    app.state.investigator_repo = investigator_repo
    app.state.dashboard_repo = InMemoryDashboardRepository(
        cases_repo=cases_repo,
        holds_repo=holds_repo,
        payments_repo=payments_repo,
        trace_repo=trace_repo,
    )

    evidence_dir = Path(tempfile.mkdtemp(prefix="prahari_e2e_ev_"))
    app.state.evidence_repo = _E2EEvidenceRepository(cases_repo)
    app.state.evidence_store = LocalQuarantinedEvidenceStore(evidence_dir)
    app.state.evidence_scanner = _E2ECleanScanner()

    cases_repo.accounts[(TENANT_PRBA, ACCT_A_VICTIM)] = AccountDirectoryRecord(
        tenant_id=TENANT_PRBA,
        id=ACCT_A_VICTIM,
        ifsc="PRBA0000102",
        account_type="INDIVIDUAL",
        status="ACTIVE",
        opened_at=now - timedelta(days=365),
        balance_paise=85_000_000,
    )

    # Seed approved evidence file flag sentinel check helper untouched
    _ = EvidenceQuarantineStatus.APPROVED

    ids = {
        "alert_a": str(alert_a.id),
        "case_a": str(case_a.id),
        "case_a_number": case_a.case_number,
        "case_b": str(case_b.id),
        "account_a": str(ACCT_A_MULE),
        "account_b": str(ACCT_B_ISOLATED),
        "payment_a": str(DECISION_A_1),
        "trace_a": str(seeded_trace.id),
        "hold_a": str(hold_a.id),
        "hold_b": str(hold_b.id),
        "draft_a": str(draft_a.id),
    }

    @app.get("/e2e/meta")
    async def e2e_meta() -> dict[str, Any]:
        cur = clock.now()
        fresh_tokens = {
            "analyst_prba": _mint_jwt(USER_ANALYST_A, settings, cur),
            "nodal_prba": _mint_jwt(USER_NODAL_A, settings, cur),
            "compliance_prba": _mint_jwt(USER_COMPLIANCE_A, settings, cur),
            "admin_prba": _mint_jwt(USER_ADMIN_A, settings, cur),
            "analyst_prbb": _mint_jwt(USER_ANALYST_B, settings, cur),
            "consortium_hub": _mint_jwt(USER_CONSORTIUM, settings, cur),
        }
        return {"tokens": fresh_tokens, "ids": ids}

    return app


def main() -> None:
    app = asyncio.run(_build_app())
    uvicorn.run(app, host="127.0.0.1", port=8010, log_level="warning")


if __name__ == "__main__":
    main()
