"""Hypothesis property tests for money allocation, INR formatting, and AES-GCM crypto."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from prahari.core import crypto, money
from tests.conftest import make_test_settings

_CFG = make_test_settings()
_RING = crypto.AesGcmKeyring(_CFG.pii_keys, "k1")


@given(
    total=st.integers(min_value=0, max_value=10_000_000_00),
    weights=st.lists(st.integers(min_value=1, max_value=1_000_000), min_size=1, max_size=25),
)
def test_largest_remainder_allocate_conserves_sum_and_bounds(total: int, weights: list[int]) -> None:
    alloc = money.largest_remainder_allocate(total, weights)
    assert len(alloc) == len(weights)
    assert sum(alloc) == total
    weight_sum = sum(weights)
    for part, weight in zip(alloc, weights, strict=True):
        assert part >= 0
        floor_share = (total * weight) // weight_sum
        assert floor_share <= part <= floor_share + 1


@given(amount=st.integers(min_value=0, max_value=10_000_000_000))
def test_format_inr_rupees_to_paise_round_trip(amount: int) -> None:
    formatted = money.format_inr(amount)
    assert formatted.startswith("₹")
    assert money.rupees_to_paise(formatted) == amount


@given(
    plaintext=st.text(min_size=0, max_size=500),
    aad=st.binary(min_size=0, max_size=64),
)
def test_aes_gcm_round_trip_property(plaintext: str, aad: bytes) -> None:
    blob = _RING.encrypt(plaintext, aad=aad)
    assert _RING.decrypt_text(blob, aad=aad) == plaintext
