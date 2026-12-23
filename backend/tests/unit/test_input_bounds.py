"""R14 input bounds (P4 item 29): list items, aware datetimes, CIDRs, balances, path params."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from prahari.api.schemas.admin import CreateApiClientRequest
from prahari.api.schemas.holds import ProposeHoldRequest
from prahari.api.schemas.investigator import DraftClaimIn
from prahari.api.schemas.trace import CreateComplaintRequest
from prahari.main import create_app
from tests.conftest import make_test_settings


def _hold(**over: Any) -> dict[str, Any]:
    return {
        "account_id": str(uuid4()),
        "scope": "AMOUNT",
        "amount_paise": 100,
        "basis": "SUSPECTED_MULE_TRANSACTION",
        "reason_codes": ["PAYEE_PASS_THROUGH_FAST"],
        **over,
    }


def test_list_items_are_bounded() -> None:
    ProposeHoldRequest.model_validate(_hold(linked_txn_refs=["RRN123"]))
    for bad in (
        _hold(reason_codes=["x" * 65]),
        _hold(reason_codes=["lower_case"]),
        _hold(linked_txn_refs=["R" * 65]),
        _hold(linked_txn_refs=[""]),
    ):
        with pytest.raises(ValidationError):
            ProposeHoldRequest.model_validate(bad)
    DraftClaimIn.model_validate({"text": "abc", "evidence_ids": ["EV:TXN:01ab-2"]})
    with pytest.raises(ValidationError):
        DraftClaimIn.model_validate({"text": "abc", "evidence_ids": ["not-an-evidence-id"]})


def test_complaint_reported_at_must_be_timezone_aware() -> None:
    base = {
        "complaint_ref": "CMP-001",
        "customer_ref": "CUST-1",
        "txn_rrns": ["RRN1"],
        "total_amount_paise": 100,
    }
    CreateComplaintRequest.model_validate({**base, "reported_at": "2026-12-12T10:00:00+05:30"})
    with pytest.raises(ValidationError):
        CreateComplaintRequest.model_validate({**base, "reported_at": datetime(2026, 12, 12, 10, 0)})  # noqa: DTZ001  # deliberately naive input under test


def test_invalid_cidr_is_a_validation_error_and_valid_ones_are_normalised() -> None:
    ok = CreateApiClientRequest.model_validate(
        {"name": "bank-core", "scopes": ["payments:score"], "allowed_ips": ["203.0.113.7", " 10.0.0.0/8 "]}
    )
    assert ok.allowed_ips == ["203.0.113.7/32", "10.0.0.0/8"]
    with pytest.raises(ValidationError):
        CreateApiClientRequest.model_validate(
            {"name": "bank-core", "scopes": ["payments:score"], "allowed_ips": ["10.0.0.300/8"]}
        )


def test_path_parameters_declare_length_limits() -> None:
    spec = create_app(make_test_settings()).openapi()
    seen: dict[str, int] = {}
    for item in spec["paths"].values():
        for op in item.values():
            for param in op.get("parameters", []) if isinstance(op, dict) else []:
                if param.get("in") == "path" and param["name"] in {
                    "customer_ref",
                    "external_ref",
                    "account_ref",
                }:
                    seen[param["name"]] = param["schema"]["maxLength"]
    assert seen == {"customer_ref": 64, "external_ref": 64, "account_ref": 96}
