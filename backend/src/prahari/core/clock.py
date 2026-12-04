"""Injectable timezone-aware UTC Clock abstractions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    """Source of current timezone-aware UTC time."""

    def now(self) -> datetime:
        """Return the current UTC datetime."""
        ...


class SystemClock:
    """Production clock reading system UTC time."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """Immutable fixed clock for deterministic unit and property tests."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            msg = "FrozenClock requires a timezone-aware datetime"
            raise ValueError(msg)
        self._at = at.astimezone(UTC)

    def now(self) -> datetime:
        return self._at


class MutableClock:
    """Mutable test clock supporting explicit advancement without sleeping."""

    def __init__(self, initial: datetime) -> None:
        if initial.tzinfo is None:
            msg = "MutableClock requires a timezone-aware datetime"
            raise ValueError(msg)
        self._now = initial.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> datetime:
        self._now = self._now + delta
        return self._now

    def set_to(self, target: datetime) -> datetime:
        if target.tzinfo is None:
            msg = "MutableClock requires a timezone-aware datetime"
            raise ValueError(msg)
        self._now = target.astimezone(UTC)
        return self._now


class OffsetClock:
    """Demo-only clock wrapper adding a fixed non-negative offset to a base clock."""

    def __init__(self, base: Clock, offset_seconds: int) -> None:
        if offset_seconds < 0:
            msg = "OffsetClock offset_seconds must be non-negative"
            raise ValueError(msg)
        self._base = base
        self._offset = timedelta(seconds=offset_seconds)

    def now(self) -> datetime:
        return self._base.now() + self._offset
