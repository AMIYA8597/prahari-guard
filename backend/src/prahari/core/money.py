"""Integer-paise monetary arithmetic, Indian digit grouping, and largest-remainder allocation."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NewType

Paise = NewType("Paise", int)

_RUPEE_PATTERN = re.compile(r"^\s*₹?\s*([0-9][0-9,]*)(?:\.(\d{1,2}))?\s*$")


def as_paise(amount: int, *, allow_zero: bool = True) -> Paise:
    """Validate an integer paise amount, rejecting bools, floats, and invalid negatives."""
    if isinstance(amount, bool) or not isinstance(amount, int):
        msg = f"Monetary amount must be int paise, got {type(amount).__name__}"
        raise TypeError(msg)
    if amount < 0 or (not allow_zero and amount == 0):
        msg = f"Monetary amount out of range: {amount}"
        raise ValueError(msg)
    return Paise(amount)


def rupees_to_paise(raw: str) -> Paise:
    """Convert an INR string (e.g. '1,23,456.78' or '₹1000') to integer Paise without floats."""
    match = _RUPEE_PATTERN.match(raw)
    if match is None:
        msg = f"Invalid INR amount string: {raw!r}"
        raise ValueError(msg)
    whole_digits = match.group(1).replace(",", "")
    frac_digits = (match.group(2) or "").ljust(2, "0")
    return Paise(int(whole_digits) * 100 + int(frac_digits))


def format_inr(amount: Paise | int) -> str:
    """Format integer paise using Indian digit grouping (e.g. '₹1,23,456.78')."""
    if isinstance(amount, bool) or not isinstance(amount, int):
        msg = f"format_inr requires int paise, got {type(amount).__name__}"
        raise TypeError(msg)
    sign = "-" if amount < 0 else ""
    abs_val = abs(amount)
    rupees, paise_part = divmod(abs_val, 100)
    s = str(rupees)
    if len(s) > 3:  # noqa: PLR2004
        last_three = s[-3:]
        rest = s[:-3]
        groups: list[str] = []
        while len(rest) > 2:  # noqa: PLR2004
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        grouped = ",".join(reversed(groups)) + "," + last_three
    else:
        grouped = s
    return f"{sign}₹{grouped}.{paise_part:02d}"


def largest_remainder_allocate(total: int, weights: Sequence[int]) -> list[int]:
    """Allocate integer total across non-negative integer weights preserving exact sum.

    Ties in fractional remainder are broken by earlier index (older lot first).
    """
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        msg = f"total must be non-negative int, got {total!r}"
        raise ValueError(msg)
    if not weights:
        if total != 0:
            msg = "Cannot allocate non-zero total across empty weights"
            raise ValueError(msg)
        return []
    for w in weights:
        if isinstance(w, bool) or not isinstance(w, int) or w < 0:
            msg = f"Weights must be non-negative ints, got {w!r}"
            raise ValueError(msg)

    weight_sum = sum(weights)
    if weight_sum <= 0:
        msg = "Sum of weights must be positive"
        raise ValueError(msg)

    floors = [(total * w) // weight_sum for w in weights]
    remainders = [(total * w) % weight_sum for w in weights]
    shortfall = total - sum(floors)

    order = sorted(range(len(weights)), key=lambda idx: (-remainders[idx], idx))
    result = list(floors)
    for idx in order[:shortfall]:
        result[idx] += 1
    return result


# Bound for balances that may legitimately be negative (overdraft): +/- 10^15 paise
# (Rs 10 lakh crore) is beyond any real account and keeps values inside bigint (R14).
BALANCE_PAISE_BOUND = 10**15
