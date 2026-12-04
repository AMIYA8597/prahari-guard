"""API, encryption, balance-ordering, batch, seeder, and performance tests for Phase B4."""

from __future__ import annotations

import base64
import time
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.application.ingest.seeder import SeedBankConfig, seed_bank_through_ingest
from prahari.application.ingest.service import IngestService
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.domain.enums import TenantKind
from prahari.main import create_app
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore
from tests.factories.db_rows import SEED_TENANT_PLATFORM, SEED_TENANT_PRBA, SEED_TENANT_PRBB
from tests.factories.ingest_fakes import FakeIngestRepository, FakeRiskFeedRepository

pytestmark = pytest.mark.api

BASE_NOW = datetime(2026, 12, 4, 14, 0, 0, tzinfo=UTC)
ACTOR_ID = UUID("01930000-0000-7000-8000-000000002001")


async def _setup_ingest_app(
    *, rate_per_sec: int = 500
) -> tuple[Any, FakeIngestRepository, FakeRiskFeedRepository, SignedClient, SignedClient, SignedClient]:
    settings = make_test_settings(
        RATE_LIMIT_DEFAULT_PER_SEC=rate_per_sec,
        RATE_LIMIT_SCORE_PER_SEC=rate_per_sec * 2,
    )
    app = create_app(settings)
    clock = MutableClock(BASE_NOW)
    auth_repo = FakeAuthRepository()
    auth_repo.register_tenant(SEED_TENANT_PRBA, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(SEED_TENANT_PRBB, "PRBB", TenantKind.BANK)
    auth_repo.register_tenant(SEED_TENANT_PLATFORM, "PLATFORM", TenantKind.PLATFORM)

    ingest_repo = FakeIngestRepository()
    ingest_repo.bank_codes[SEED_TENANT_PRBA] = "PRBA"
    ingest_repo.bank_codes[SEED_TENANT_PRBB] = "PRBB"
    risk_repo = FakeRiskFeedRepository()

    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.ingest_repo = ingest_repo
    app.state.risk_feed_repo = risk_repo

    issued_a = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=SEED_TENANT_PRBA,
            name="feed-a",
            scopes=["ingest:write"],
            allowed_ips=None,
            created_by=ACTOR_ID,
        ),
    )
    issued_b = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=SEED_TENANT_PRBB,
            name="feed-b",
            scopes=["ingest:write"],
            allowed_ips=None,
            created_by=ACTOR_ID,
        ),
    )
    issued_plat = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=SEED_TENANT_PLATFORM,
            name="plat-feeds",
            scopes=["admin:risk_feeds"],
            allowed_ips=None,
            created_by=ACTOR_ID,
        ),
    )

    client_a = SignedClient(
        base_url="http://test",
        api_key=issued_a.api_key,
        signing_secret=base64.b64decode(issued_a.signing_secret_b64),
        transport=ASGITransport(app=app),
        clock=clock,
    )
    client_b = SignedClient(
        base_url="http://test",
        api_key=issued_b.api_key,
        signing_secret=base64.b64decode(issued_b.signing_secret_b64),
        transport=ASGITransport(app=app),
        clock=clock,
    )
    client_plat = SignedClient(
        base_url="http://test",
        api_key=issued_plat.api_key,
        signing_secret=base64.b64decode(issued_plat.signing_secret_b64),
        transport=ASGITransport(app=app),
        clock=clock,
    )
    return app, ingest_repo, risk_repo, client_a, client_b, client_plat


async def test_ingest_happy_path_encryption_balance_ordering_and_outbox() -> None:
    """Happy path across all ingestion endpoints, PII encryption, balance ordering, and no-PII outbox."""
    _app, repo, risk_repo, client_a, client_b, client_plat = await _setup_ingest_app()
    async with client_a, client_b, client_plat:
        # 1. Upsert customer with PII
        cust_resp = await client_a.put(
            "/v1/customers/CIF-PRBA-001",
            json_body={
                "customer_type": "INDIVIDUAL",
                "full_name": "Rohan Synthetic Sharma",
                "mobile": "+91 98765 43210",
                "email": "rohan.synth@example.test",
                "birth_year": 1982,
                "preferred_language": "hi",
            },
        )
        assert cust_resp.status_code == HTTPStatus.OK
        assert cust_resp.json()["created"] is True

        # Verify raw encrypted columns contain NO plaintext PII
        stored_cust = repo.customers[(SEED_TENANT_PRBA, "CIF-PRBA-001")]
        assert b"98765" not in stored_cust["mobile_enc"]
        assert b"Rohan" not in stored_cust["full_name_enc"]
        assert b"rohan.synth" not in stored_cust["email_enc"]

        # 2. Upsert account
        acct_resp = await client_a.put(
            "/v1/accounts/PRBA0000001:000123456789",
            json_body={
                "customer_ref": "CIF-PRBA-001",
                "ifsc": "PRBA0000001",
                "account_number": "000123456789",
                "account_type": "INDIVIDUAL",
                "opened_at": "2025-01-01T00:00:00+05:30",
                "declared_profile": {
                    "occupation": "SALARIED",
                    "income_band": "5L_15L",
                    "expected_monthly_credit_paise": 8_000_000,
                    "expected_monthly_txn_count": 10,
                },
                "balance_paise": 500_000,
                "balance_as_of": BASE_NOW.isoformat(),
            },
        )
        assert acct_resp.status_code == HTTPStatus.OK
        acct_id = acct_resp.json()["account_id"]

        stored_acct = next(iter(repo.accounts.values()))
        assert b"000123456789" not in stored_acct["account_number_enc"]

        # Cross-tenant 404 when tenant B accesses tenant A's account
        cross_vpa = await client_b.post(
            "/v1/accounts/PRBA0000001:000123456789/vpas",
            json_body={"vpa": "rohan.s@prba"},
        )
        assert cross_vpa.status_code == HTTPStatus.NOT_FOUND

        # 3. Add VPA
        vpa_resp = await client_a.post(
            "/v1/accounts/PRBA0000001:000123456789/vpas",
            json_body={"vpa": "Rohan.S@PRBA"},
        )
        assert vpa_resp.status_code == HTTPStatus.CREATED
        assert vpa_resp.json()["vpa_normalised"] == "rohan.s@prba"
        assert vpa_resp.json()["account_id"] == acct_id

        # 4. Liquidity event
        liq_resp = await client_a.post(
            "/v1/liquidity-events",
            json_body={
                "customer_ref": "CIF-PRBA-001",
                "account_ref": "PRBA0000001:000123456789",
                "kind": "FD_PREMATURE_CLOSURE",
                "amount_paise": 1_000_000,
                "occurred_at": BASE_NOW.isoformat(),
            },
        )
        assert liq_resp.status_code == HTTPStatus.CREATED

        # 5. Transactions: older txn does NOT overwrite balance; newer updates balance
        older_txn = {
            "txn_ref": "TXN-OLD-1",
            "occurred_at": (BASE_NOW - timedelta(hours=2)).isoformat(),
            "rrn": "123456789011",
            "rail": "UPI",
            "direction": "CREDIT",
            "account_ref": "PRBA0000001:000123456789",
            "counterparty_kind": "VPA",
            "counterparty_identifier": "payer.one@prbb",
            "counterparty_bank_code": "PRBB",
            "amount_paise": 100_000,
            "balance_after_paise": 200_000,
            "channel": "MOBILE_APP",
            "device_id": "dev-123",
            "status": "COMPLETED",
        }
        t_old = await client_a.post("/v1/transactions", json_body=older_txn)
        assert t_old.status_code == HTTPStatus.CREATED
        assert stored_acct["balance_paise"] == 500_000  # unchanged by older txn

        newer_txn = {
            **older_txn,
            "txn_ref": "TXN-NEW-1",
            "occurred_at": (BASE_NOW + timedelta(minutes=5)).isoformat(),
            "balance_after_paise": 600_000,
        }
        t_new = await client_a.post("/v1/transactions", json_body=newer_txn)
        assert t_new.status_code == HTTPStatus.CREATED
        assert stored_acct["balance_paise"] == 600_000

        # Idempotent replay + conflict
        t_dup = await client_a.post("/v1/transactions", json_body=newer_txn)
        assert t_dup.status_code == HTTPStatus.CREATED
        assert t_dup.json()["status"] == "duplicate"

        t_conflict = await client_a.post(
            "/v1/transactions",
            json_body={**newer_txn, "amount_paise": 999_999},
        )
        assert t_conflict.status_code == HTTPStatus.CONFLICT

        # Outbox payload contains no PII
        assert len(repo.outbox) == 2
        outbox_str = str(repo.outbox[0]["payload"])
        assert "payer.one@prbb" not in outbox_str
        assert "98765" not in outbox_str

        # 6. Risk feeds (platform scope)
        rf1 = await client_plat.post(
            "/v1/admin/risk-feeds/mobile",
            json_body={
                "items": [
                    {
                        "mobile": "+91 98765 43210",
                        "level": "HIGH",
                        "source": "DOT_FRI_SYNTH",
                        "listed_at": BASE_NOW.isoformat(),
                    }
                ]
            },
        )
        rf2 = await client_plat.post(
            "/v1/admin/risk-feeds/revoked-mobiles",
            json_body={"items": [{"mobile": "09876543210", "revoked_at": BASE_NOW.isoformat()}]},
        )
        assert rf1.status_code == HTTPStatus.OK
        assert rf1.json()["upserted"] == 1
        assert rf2.status_code == HTTPStatus.OK
        assert rf2.json()["upserted"] == 1
        assert len(risk_repo.mobile_risk) == 1
        assert len(risk_repo.revoked_mobiles) == 1


async def test_ingest_batch_partial_failure_and_validation_errors() -> None:
    """Batch endpoint returns per-item created/duplicate/error summary; invalid inputs get 422."""
    _app, _repo, _risk, client_a, _b, _plat = await _setup_ingest_app()
    async with client_a:
        await client_a.put(
            "/v1/customers/CIF-B1",
            json_body={"customer_type": "INDIVIDUAL", "full_name": "Synthetic User"},
        )
        await client_a.put(
            "/v1/accounts/PRBA0000001:111122223333",
            json_body={
                "customer_ref": "CIF-B1",
                "ifsc": "PRBA0000001",
                "account_number": "111122223333",
                "account_type": "INDIVIDUAL",
                "opened_at": BASE_NOW.isoformat(),
                "declared_profile": {
                    "occupation": "SALARIED",
                    "income_band": "5L_15L",
                    "expected_monthly_credit_paise": 5_000_000,
                    "expected_monthly_txn_count": 5,
                },
            },
        )

        # Validation: naive datetime + extra field forbidden
        bad = await client_a.post(
            "/v1/transactions",
            json_body={
                "txn_ref": "BAD-1",
                "occurred_at": "2026-12-04T10:00:00",
                "rail": "UPI",
                "direction": "CREDIT",
                "account_ref": "PRBA0000001:111122223333",
                "amount_paise": 1000,
                "unexpected": True,
            },
        )
        assert bad.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

        valid_item = {
            "txn_ref": "BATCH-1",
            "occurred_at": BASE_NOW.isoformat(),
            "rail": "UPI",
            "direction": "CREDIT",
            "account_ref": "PRBA0000001:111122223333",
            "amount_paise": 250_000,
        }
        batch_resp = await client_a.post(
            "/v1/transactions:batch",
            json_body={
                "items": [
                    valid_item,
                    valid_item,
                    {**valid_item, "txn_ref": "BATCH-2", "account_ref": "PRBA0000001:UNKNOWN"},
                    {**valid_item, "txn_ref": "BATCH-3", "amount_paise": 300_000},
                    {**valid_item, "amount_paise": 999_999},
                ]
            },
        )
        assert batch_resp.status_code == HTTPStatus.OK
        body = batch_resp.json()
        assert body["summary"] == {"total": 5, "created": 2, "duplicate": 1, "error": 2}
        assert [r["status"] for r in body["results"]] == [
            "created",
            "duplicate",
            "error",
            "created",
            "error",
        ]


async def test_seed_bank_deterministic_through_ingest_service() -> None:
    """prahari seed-bank logic produces deterministic synthetic customers, accounts, and VPAs."""
    repo = FakeIngestRepository()
    svc = IngestService(repo=repo, settings=make_test_settings(), clock=MutableClock(BASE_NOW))
    summary = await seed_bank_through_ingest(
        service=svc,
        cfg=SeedBankConfig(
            tenant_id=SEED_TENANT_PRBA,
            tenant_code="PRBA",
            bank_code="PRBA",
            customers_count=20,
            seed=42,
        ),
    )
    assert summary.customers == 20
    assert summary.accounts == 20
    assert summary.vpas == 20
    assert len(repo.customers) == 20
    assert len(repo.accounts) == 20
    assert len(repo.vpas) == 20


@pytest.mark.slow
async def test_ingest_batch_1000_transactions_under_2s() -> None:
    """Performance test: 1,000 transactions via batch API complete under 2 seconds locally."""
    _app, _repo, _risk, client_a, _b, _plat = await _setup_ingest_app(rate_per_sec=1000)
    async with client_a:
        await client_a.put(
            "/v1/customers/CIF-PERF",
            json_body={"customer_type": "INDIVIDUAL", "full_name": "Perf Synthetic"},
        )
        await client_a.put(
            "/v1/accounts/PRBA0000001:999900001111",
            json_body={
                "customer_ref": "CIF-PERF",
                "ifsc": "PRBA0000001",
                "account_number": "999900001111",
                "account_type": "INDIVIDUAL",
                "opened_at": BASE_NOW.isoformat(),
                "declared_profile": {
                    "occupation": "SALARIED",
                    "income_band": "5L_15L",
                    "expected_monthly_credit_paise": 5_000_000,
                    "expected_monthly_txn_count": 50,
                },
            },
        )
        items = [
            {
                "txn_ref": f"PERF-{i:04d}",
                "occurred_at": (BASE_NOW + timedelta(seconds=i)).isoformat(),
                "rail": "UPI",
                "direction": "CREDIT",
                "account_ref": "PRBA0000001:999900001111",
                "amount_paise": 100_000 + i,
            }
            for i in range(1000)
        ]
        t0 = time.perf_counter()
        resp = await client_a.post("/v1/transactions:batch", json_body={"items": items})
        elapsed = time.perf_counter() - t0
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()["summary"]["created"] == 1000
    assert elapsed < 2.0, f"1,000 batch ingest took {elapsed:.3f}s (>= 2.0s)"
