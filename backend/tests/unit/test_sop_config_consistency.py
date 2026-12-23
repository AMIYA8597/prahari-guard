"""R21: every SOP key is either consumed or validated; inconsistent configs are refused at load."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from prahari.adapters.config_files import default_sop_config
from prahari.domain.sop_config import SopConfig


def _raw(**overrides: Any) -> dict[str, Any]:
    raw = default_sop_config().model_dump(mode="json")
    raw.update(overrides)
    return raw


def test_shipped_config_is_consistent() -> None:
    cfg = default_sop_config()
    assert cfg.auto_release_on_day == cfg.continuation_wait_days + 1
    assert cfg.account_level.requires_second_approval is True


def test_auto_release_day_must_follow_the_continuation_wait() -> None:
    with pytest.raises(ValidationError, match="continuation_wait_days"):
        SopConfig.model_validate(_raw(continuation_wait_days=20))


def test_auto_release_cannot_exceed_the_maximum_hold() -> None:
    with pytest.raises(ValidationError, match="max_hold_days"):
        SopConfig.model_validate(_raw(continuation_wait_days=59, auto_release_on_day=60, max_hold_days=45))


def test_account_level_second_approval_cannot_be_disabled() -> None:
    raw = _raw()
    raw["account_level"] = {**raw["account_level"], "requires_second_approval": False}
    with pytest.raises(ValidationError):
        SopConfig.model_validate(raw)


def test_reference_date_source_selects_the_auto_release_clock_start() -> None:
    decided = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
    reported = decided - timedelta(days=2)
    by_decision = SopConfig.model_validate(_raw(reference_date_source="CONTINUE_DECISION_AT"))
    by_ncrp = SopConfig.model_validate(_raw(reference_date_source="NCRP_REPORTED_AT"))
    assert by_decision.auto_release_reference(decision_at=decided, ncrp_reported_at=reported) == decided
    assert by_ncrp.auto_release_reference(decision_at=decided, ncrp_reported_at=reported) == reported
    assert by_ncrp.auto_release_reference(decision_at=decided, ncrp_reported_at=None) == decided
