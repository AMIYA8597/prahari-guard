"""Unit tests for Phase B8 domain rules (IST alert dedupe, SLAs, kirana false-positive guard)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from prahari.adapters.models.yaml_loader import load_baseline_mule_model
from prahari.core.errors import InvalidStateTransitionError, ValidationError
from prahari.domain.cases import (
    alert_dedupe_key,
    case_sla_due,
    classify_mule_alert_severity,
    ensure_case_open,
    severity_to_priority,
    validate_case_closure_status,
)
from prahari.domain.enums import AlertKind, AlertSeverity, CaseStatus
from prahari.domain.features import MuleFeatureVector


def test_ist_alert_dedupe_key_crosses_ist_midnight() -> None:
    """18:29 UTC is 23:59 IST same day; 18:31 UTC is 00:01 IST next calendar day."""
    acct_id = uuid4()
    before_ist_midnight = datetime(2026, 12, 4, 18, 29, 0, tzinfo=UTC)
    after_ist_midnight = datetime(2026, 12, 4, 18, 31, 0, tzinfo=UTC)

    k1 = alert_dedupe_key(kind=AlertKind.PAYEE_MULE_RISK, subject_id=acct_id, at=before_ist_midnight)
    k2 = alert_dedupe_key(kind=AlertKind.PAYEE_MULE_RISK, subject_id=acct_id, at=after_ist_midnight)
    assert k1.endswith(":2026-12-04")
    assert k2.endswith(":2026-12-05")
    assert k1 != k2


def test_priority_sla_and_case_closure_guards() -> None:
    """Verify P1-P4 SLAs, alert severity thresholds, and terminal case guards."""
    t0 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    assert severity_to_priority(AlertSeverity.CRITICAL) == 1
    assert case_sla_due(priority=1, opened_at=t0) == t0 + timedelta(hours=2)
    assert case_sla_due(priority=2, opened_at=t0) == t0 + timedelta(hours=8)
    assert case_sla_due(priority=3, opened_at=t0) == t0 + timedelta(hours=24)
    assert case_sla_due(priority=4, opened_at=t0) == t0 + timedelta(hours=72)

    assert classify_mule_alert_severity(0.45) is None
    assert classify_mule_alert_severity(0.60) is AlertSeverity.MEDIUM
    assert classify_mule_alert_severity(0.75) is AlertSeverity.HIGH
    assert classify_mule_alert_severity(0.90) is AlertSeverity.CRITICAL

    ensure_case_open(CaseStatus.IN_REVIEW)
    assert validate_case_closure_status(CaseStatus.CLOSED_FALSE_POSITIVE) is CaseStatus.CLOSED_FALSE_POSITIVE

    with pytest.raises(InvalidStateTransitionError):
        ensure_case_open(CaseStatus.CLOSED_CONFIRMED)
    with pytest.raises(ValidationError):
        validate_case_closure_status(CaseStatus.IN_REVIEW)


def test_legitimate_kirana_merchant_does_not_trip_mule_alert() -> None:
    """T-E2E-03 domain signal: high fan-in merchant within declared profile stays below threshold."""
    model = load_baseline_mule_model()
    kirana_vec = MuleFeatureVector(
        account_age_days=800,
        credits_24h_count=85,
        credits_24h_paise=4_500_000,
        distinct_payers_24h=72,
        distinct_payer_banks_24h=8,
        pass_through_ratio_1h=0.15,  # keeps float in account for inventory settlement
        median_dwell_minutes=720.0,  # 12h dwell, not rapid pass-through
        credits_30d_paise=120_000_000,
        declared_ratio_30d=0.85,  # matches declared kirana monthly turnover
        dormant_reactivated=False,
        new_device_before_burst=False,
    )
    res = model.score(kirana_vec)
    # Only fan_in + multi_bank fire (-3.5 + 1.0 + 0.8 = -1.7 -> sigmoid ≈ 0.154 < 0.55)
    assert res.score < 0.25
    assert classify_mule_alert_severity(res.score) is None
