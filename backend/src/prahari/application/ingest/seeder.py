"""Deterministic synthetic bank seeder running strictly through IngestService."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from faker import Faker

from prahari.application.ingest.schemas import (
    AddVpaRequest,
    DeclaredProfile,
    UpsertAccountRequest,
    UpsertCustomerRequest,
)
from prahari.application.ingest.service import IngestService
from prahari.domain.enums import AccountStatus, AccountType, CustomerType, KycRiskCategory, Language

_OCCUPATIONS: tuple[tuple[str, str, int, int], ...] = (
    ("SALARIED", "5L_15L", 8_500_000, 12),
    ("SELF_EMPLOYED", "5L_15L", 10_000_000, 25),
    ("KIRANA_MERCHANT", "10L_25L", 25_000_000, 180),
    ("RETIRED_PENSIONER", "2L_5L", 3_500_000, 6),
    ("STUDENT", "UNDER_2L", 1_000_000, 15),
)


@dataclass(frozen=True)
class SeedBankConfig:
    tenant_id: UUID
    tenant_code: str
    bank_code: str
    customers_count: int
    seed: int


@dataclass(frozen=True)
class SeedBankSummary:
    tenant_code: str
    customers: int
    accounts: int
    vpas: int


async def seed_bank_through_ingest(
    *,
    service: IngestService,
    cfg: SeedBankConfig,
) -> SeedBankSummary:
    """Seed deterministic synthetic customers, accounts, and VPAs via IngestService."""
    faker = Faker("en_IN")
    faker.seed_instance(cfg.seed)
    rng = faker.random

    now = service.clock.now()
    ifsc = f"{cfg.bank_code}0000001"
    vpa_psp = cfg.bank_code.lower()
    created_accts = 0
    created_vpas = 0

    for idx in range(cfg.customers_count):
        ext_ref = f"CIF-{cfg.tenant_code}-{cfg.seed}-{idx:05d}"
        mobile = f"+91{rng.choice(['6', '7', '8', '9'])}{rng.randint(100000000, 999999999)}"
        lang = rng.choice([Language.EN, Language.HI, Language.BN])
        birth_year = rng.randint(1945, 2004)
        is_pwd = rng.random() < 0.04  # noqa: PLR2004
        kyc = rng.choice([KycRiskCategory.LOW, KycRiskCategory.LOW, KycRiskCategory.MEDIUM])
        full_name = f"[SYNTHETIC] {faker.name()}"

        await service.upsert_customer(
            cfg.tenant_id,
            ext_ref,
            UpsertCustomerRequest(
                customer_type=CustomerType.INDIVIDUAL,
                full_name=full_name,
                mobile=mobile,
                email=f"synth.{cfg.tenant_code.lower()}.{cfg.seed}.{idx}@example.test",
                birth_year=birth_year,
                is_person_with_disability=is_pwd,
                preferred_language=lang,
                kyc_risk_category=kyc,
            ),
        )

        occ, band, exp_credit, exp_txns = rng.choice(_OCCUPATIONS)
        acct_num = f"{cfg.seed:04d}{idx:08d}"
        acct_ref = f"{ifsc}:{acct_num}"
        opened_days = rng.randint(15, 1800)
        balance_paise = rng.randint(50_000, 15_000_000)
        acct_type = AccountType.SOLE_PROPRIETORSHIP if occ == "KIRANA_MERCHANT" else AccountType.INDIVIDUAL

        await service.upsert_account(
            cfg.tenant_id,
            acct_ref,
            UpsertAccountRequest(
                customer_ref=ext_ref,
                ifsc=ifsc,
                account_number=acct_num,
                account_type=acct_type,
                status=AccountStatus.ACTIVE,
                opened_at=now - timedelta(days=opened_days),
                declared_profile=DeclaredProfile(
                    occupation=occ,
                    income_band=band,
                    expected_monthly_credit_paise=exp_credit,
                    expected_monthly_txn_count=exp_txns,
                ),
                balance_paise=balance_paise,
                balance_as_of=now,
            ),
        )
        created_accts += 1

        vpa = f"synth.{cfg.tenant_code.lower()}.{cfg.seed}.{idx}@{vpa_psp}"
        await service.add_vpa(
            cfg.tenant_id,
            acct_ref,
            AddVpaRequest(vpa=vpa, ifsc=ifsc),
        )
        created_vpas += 1

    return SeedBankSummary(
        tenant_code=cfg.tenant_code,
        customers=cfg.customers_count,
        accounts=created_accts,
        vpas=created_vpas,
    )
