"""Payee identity must never be guessed or stored under an unkeyed hash (R1, R13)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError as PydanticValidationError

from prahari.api.schemas.payments import ScorePayeeRef
from prahari.application.payments.scoring_service import ScoreInput, _resolve_payee_hashes
from prahari.core.crypto import BlindIndexer, ConsortiumHasher
from prahari.core.errors import ValidationError
from prahari.domain.enums import CounterpartyKind, IdentifierType, PaymentRail
from prahari.domain.scoring import SessionSignals
from tests.conftest import make_test_settings

_S = make_test_settings()
BLIND = BlindIndexer(_S.blind_index_key_bytes)
CONS = ConsortiumHasher(_S.consortium_keys, _S.CONSORTIUM_ACTIVE_KID)

BASE = ScoreInput(
    txn_ref="T-1",
    rail=PaymentRail.UPI,
    initiated_at=datetime(2026, 12, 13, 6, 0, tzinfo=UTC),
    payer_account_ref="PRBA0000001:100000000001",
    payer_customer_ref="C-1",
    payee_kind=CounterpartyKind.ACCOUNT,
    payee_vpa=None,
    payee_ifsc=None,
    payee_account_number="200000000002",
    payee_mobile=None,
    payee_verified_merchant=False,
    amount_paise=10_000,
    channel="MOBILE_APP",
    session=SessionSignals(),
    raw_payload={},
)


def test_account_payee_without_ifsc_is_rejected_not_assigned_a_default_bank() -> None:
    with pytest.raises(ValidationError, match="ifsc"):
        _resolve_payee_hashes(BASE, blind=BLIND, consortium=CONS)
    with pytest.raises(PydanticValidationError, match="ifsc"):
        ScorePayeeRef(kind=CounterpartyKind.ACCOUNT, account_number="200000000002")


def test_same_account_number_at_two_banks_gets_two_identities() -> None:
    a, _ = _resolve_payee_hashes(replace(BASE, payee_ifsc="PRBA0000001"), blind=BLIND, consortium=CONS)
    b, _ = _resolve_payee_hashes(replace(BASE, payee_ifsc="PRBB0000001"), blind=BLIND, consortium=CONS)
    assert a != b
    assert a == BLIND.digest(IdentifierType.ACCOUNT, "PRBA0000001:200000000002")


def test_merchant_payees_use_keyed_indexes_and_never_share_one() -> None:
    m1 = replace(
        BASE, payee_kind=CounterpartyKind.MERCHANT, payee_account_number=None, payee_vpa="shop1@prbb"
    )
    m2 = replace(m1, payee_vpa="shop2@prbb")
    b1, n1 = _resolve_payee_hashes(m1, blind=BLIND, consortium=CONS)
    b2, _ = _resolve_payee_hashes(m2, blind=BLIND, consortium=CONS)
    assert b1 == BLIND.digest(IdentifierType.VPA, "shop1@prbb")
    assert b1 != b2
    assert n1 is not None


def test_payee_with_no_identifier_is_rejected() -> None:
    bare = replace(BASE, payee_kind=CounterpartyKind.CASH, payee_account_number=None)
    with pytest.raises(ValidationError, match="needs a vpa"):
        _resolve_payee_hashes(bare, blind=BLIND, consortium=CONS)
    with pytest.raises(PydanticValidationError, match="needs a vpa"):
        ScorePayeeRef(kind=CounterpartyKind.MERCHANT)
