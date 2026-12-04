"""SOP configuration schema and YAML loader (S8.5 + I-01..I-10)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from prahari.core.timeutil import DayCounting
from prahari.domain.enums import AccountType, Role

_DEFAULT_SOP_PATH = Path(__file__).resolve().parents[3] / "config" / "sop" / "rbi_draft_2026_09_11.yaml"


class NotifySopConfig(BaseModel):
    """SOP notice SLA configuration (I-02)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    digital_sla_minutes: int = Field(ge=1, le=60)
    non_digital: Literal["END_OF_NEXT_DAY"] = "END_OF_NEXT_DAY"


class AccountLevelSopConfig(BaseModel):
    """SOP last-resort account-level hold approval controls (I-10)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    requires_second_approval: bool = True
    second_approver_role: Role = Role.COMPLIANCE_OFFICER
    min_justification_chars: int = Field(ge=20, le=2000)


class RetentionSopConfig(BaseModel):
    """SOP record retention settings (I-07)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    years_from_hold: int = Field(ge=1, le=30)
    years_from_account_closure: int = Field(ge=1, le=30)
    rule: Literal["MAX", "MIN"] = "MAX"


class SopConfig(BaseModel):
    """Validated RBI Draft SOP configuration loaded from versioned YAML."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sop_version: str = Field(min_length=1, max_length=128)
    source_url: str
    status: Literal["DRAFT", "FINAL"]
    implement_by: str
    min_amount_paise: int = Field(ge=1)
    excluded_account_types: frozenset[AccountType]
    day_counting: DayCounting
    timezone: str = "Asia/Kolkata"
    notify: NotifySopConfig
    explanation_window_days: int = Field(ge=1, le=90)
    decision_after_explanation_days: int = Field(ge=1, le=90)
    decision_without_explanation_days: int = Field(ge=1, le=90)
    continuation_wait_days: int = Field(ge=1, le=90)
    auto_release_on_day: int = Field(ge=1, le=90)
    max_hold_days: int = Field(ge=1, le=180)
    reference_date_source: Literal["CONTINUE_DECISION_AT", "NCRP_REPORTED_AT"]
    late_explanation_policy: Literal["ACCEPT_AS_INFORMATION", "REJECT"]
    missed_decision_policy: Literal["BREACH_AND_ESCALATE", "AUTO_RELEASE"]
    account_level: AccountLevelSopConfig
    retention: RetentionSopConfig
    grievance_resolution_days: int = Field(ge=1, le=180)
    str_required_when_mule_established: bool = True
    str_check_after_days: int = Field(ge=1, le=90)


def load_sop_config(path: Path | None = None) -> SopConfig:
    """Load and validate an SOP configuration YAML file."""
    target = path or _DEFAULT_SOP_PATH
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    return SopConfig.model_validate(raw)


@lru_cache(maxsize=4)
def default_sop_config() -> SopConfig:
    """Return cached default SOP configuration from `backend/config/sop/rbi_draft_2026_09_11.yaml`."""
    return load_sop_config(_DEFAULT_SOP_PATH)
