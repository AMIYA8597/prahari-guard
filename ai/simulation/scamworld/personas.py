"""Simulated institutions and customer personas with explicit behavioural parameters."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class InstitutionSpec:
    institution_id: str
    institution_type: str
    ifsc_prefix: str
    population_weight: float
    risk_posture: str
    namespace_prefix: str


SIMULATED_INSTITUTIONS: tuple[InstitutionSpec, ...] = (
    InstitutionSpec(
        institution_id="PRBA",
        institution_type="RETAIL_BANK",
        ifsc_prefix="PRBA0001",
        population_weight=0.35,
        risk_posture="STANDARD",
        namespace_prefix="SW_PRBA",
    ),
    InstitutionSpec(
        institution_id="PRBB",
        institution_type="DIGITAL_PSP_BANK",
        ifsc_prefix="PRBB0002",
        population_weight=0.30,
        risk_posture="SENSITIVE",
        namespace_prefix="SW_PRBB",
    ),
    InstitutionSpec(
        institution_id="PRBC",
        institution_type="COOPERATIVE_BANK",
        ifsc_prefix="PRBC0003",
        population_weight=0.20,
        risk_posture="CONSERVATIVE",
        namespace_prefix="SW_PRBC",
    ),
    InstitutionSpec(
        institution_id="PRBD",
        institution_type="PAYMENTS_BANK",
        ifsc_prefix="PRBD0004",
        population_weight=0.15,
        risk_posture="HIGH_THROUGHPUT",
        namespace_prefix="SW_PRBD",
    ),
)


@dataclass(frozen=True, slots=True)
class PersonaSpec:
    name: str
    population_weight: float
    age_min: int
    age_max: int
    account_type_class: str
    verified_merchant: bool
    declared_monthly_credit_paise: int
    median_txn_paise: int
    daily_txn_rate: float
    active_hour_ist_mean: float
    active_hour_ist_std: float
    new_payee_prob: float
    high_fan_in_legit: bool = False


PERSONA_SPECS: dict[str, PersonaSpec] = {
    "salaried_employee": PersonaSpec(
        name="salaried_employee",
        population_weight=0.22,
        age_min=24,
        age_max=55,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=8_500_000,
        median_txn_paise=120_000,
        daily_txn_rate=1.6,
        active_hour_ist_mean=14.0,
        active_hour_ist_std=4.0,
        new_payee_prob=0.10,
    ),
    "student": PersonaSpec(
        name="student",
        population_weight=0.10,
        age_min=18,
        age_max=25,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=1_800_000,
        median_txn_paise=35_000,
        daily_txn_rate=2.0,
        active_hour_ist_mean=16.5,
        active_hour_ist_std=4.5,
        new_payee_prob=0.18,
    ),
    "senior_citizen_70_plus": PersonaSpec(
        name="senior_citizen_70_plus",
        population_weight=0.08,
        age_min=70,
        age_max=86,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=4_500_000,
        median_txn_paise=95_000,
        daily_txn_rate=0.7,
        active_hour_ist_mean=11.0,
        active_hour_ist_std=2.5,
        new_payee_prob=0.05,
    ),
    "kirana_merchant": PersonaSpec(
        name="kirana_merchant",
        population_weight=0.10,
        age_min=28,
        age_max=60,
        account_type_class="SOLE_PROPRIETORSHIP",
        verified_merchant=True,
        declared_monthly_credit_paise=45_000_000,
        median_txn_paise=65_000,
        daily_txn_rate=4.5,
        active_hour_ist_mean=14.5,
        active_hour_ist_std=3.8,
        new_payee_prob=0.08,
        high_fan_in_legit=True,
    ),
    "gig_worker": PersonaSpec(
        name="gig_worker",
        population_weight=0.10,
        age_min=20,
        age_max=45,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=3_200_000,
        median_txn_paise=45_000,
        daily_txn_rate=2.4,
        active_hour_ist_mean=15.0,
        active_hour_ist_std=5.0,
        new_payee_prob=0.16,
    ),
    "small_business_owner": PersonaSpec(
        name="small_business_owner",
        population_weight=0.10,
        age_min=30,
        age_max=62,
        account_type_class="PARTNERSHIP",
        verified_merchant=True,
        declared_monthly_credit_paise=80_000_000,
        median_txn_paise=450_000,
        daily_txn_rate=3.0,
        active_hour_ist_mean=13.5,
        active_hour_ist_std=3.0,
        new_payee_prob=0.14,
        high_fan_in_legit=True,
    ),
    "freelancer": PersonaSpec(
        name="freelancer",
        population_weight=0.08,
        age_min=22,
        age_max=48,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=12_000_000,
        median_txn_paise=220_000,
        daily_txn_rate=1.3,
        active_hour_ist_mean=16.0,
        active_hour_ist_std=4.8,
        new_payee_prob=0.15,
    ),
    "retired_individual": PersonaSpec(
        name="retired_individual",
        population_weight=0.07,
        age_min=60,
        age_max=69,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=5_500_000,
        median_txn_paise=110_000,
        daily_txn_rate=0.9,
        active_hour_ist_mean=11.5,
        active_hour_ist_std=3.0,
        new_payee_prob=0.06,
    ),
    "high_freq_trader_like": PersonaSpec(
        name="high_freq_trader_like",
        population_weight=0.05,
        age_min=24,
        age_max=50,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=35_000_000,
        median_txn_paise=850_000,
        daily_txn_rate=3.8,
        active_hour_ist_mean=12.5,
        active_hour_ist_std=2.8,
        new_payee_prob=0.12,
    ),
    "normal_household": PersonaSpec(
        name="normal_household",
        population_weight=0.10,
        age_min=26,
        age_max=60,
        account_type_class="INDIVIDUAL",
        verified_merchant=False,
        declared_monthly_credit_paise=5_000_000,
        median_txn_paise=80_000,
        daily_txn_rate=1.4,
        active_hour_ist_mean=13.5,
        active_hour_ist_std=3.5,
        new_payee_prob=0.09,
    ),
}
