"""Aggregate a single instrument's chronological closed OHLCV observations."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from indiabt.core.timeframe import (
    CalendarProtocol,
    PartialBarPolicy,
    SessionSpec,
    Timeframe,
    bucket,
)
from indiabt.error_memory import ErrorMemory
from indiabt.errors import DataError


@dataclass(frozen=True, slots=True)
class Bar:
    """Prices and volume become observable at bar_end."""

    bar_start: datetime
    bar_end: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    open_interest: float | None = None

    def __post_init__(self) -> None:
        if (
            self.bar_start.utcoffset() is None
            or self.bar_end.utcoffset() is None
            or self.bar_end <= self.bar_start
        ):
            raise DataError("Invalid bar timestamps")
        if (
            not all(
                map(isfinite, (self.open, self.high, self.low, self.close, self.volume))
            )
            or self.volume < 0
            or not self.low <= min(self.open, self.close)
            or not max(self.open, self.close) <= self.high
            or (self.open_interest is not None and not isfinite(self.open_interest))
        ):
            raise DataError("Invalid OHLCV or open interest")


def combine(first: Bar, last: Bar) -> Bar:
    """Append one later observation to an aggregate."""
    return Bar(
        first.bar_start,
        last.bar_end,
        first.open,
        max(first.high, last.high),
        min(first.low, last.low),
        last.close,
        first.volume + last.volume,
        last.open_interest,
    )


class CheckedBuilder(ABC):
    """Record rejected observations in the run's supplied anomaly store."""

    def __init__(self, error_memory: ErrorMemory | None = None) -> None:
        self.error_memory = error_memory
        self.last_end: datetime | None = None

    def consume(self, bar: Bar) -> tuple[Bar, ...]:
        try:
            if self.last_end is not None and bar.bar_start < self.last_end:
                raise DataError("Base bars overlap or arrive out of order")
            result = self._consume(bar)
        except DataError as exc:
            if self.error_memory is not None:
                self.error_memory.record(
                    exc,
                    {
                        "bar_start": bar.bar_start.isoformat(),
                        "builder": type(self).__name__,
                    },
                )
            raise
        self.last_end = bar.bar_end
        return result

    @abstractmethod
    def _consume(self, bar: Bar) -> tuple[Bar, ...]: ...


class TimeAccumulator(CheckedBuilder):
    """Keep a single pending bucket; release it once the source clock reaches its end."""

    def __init__(
        self,
        timeframe: Timeframe,
        session: SessionSpec,
        calendar: CalendarProtocol,
        policy: PartialBarPolicy = PartialBarPolicy.EMIT,
        *,
        error_memory: ErrorMemory | None = None,
    ):
        super().__init__(error_memory)
        self.config = timeframe, session, calendar, policy
        self.pending: Bar | None = None

    def _consume(self, bar: Bar) -> tuple[Bar, ...]:
        bounds = bucket(bar.bar_start, bar.bar_end, *self.config)
        closed = []
        if self.pending and self.pending.bar_end <= bar.bar_start:
            closed.append(self.pending)
            self.pending = None
        if bounds:
            merged = combine(self.pending, bar) if self.pending else bar
            self.pending = Bar(
                *bounds,
                merged.open,
                merged.high,
                merged.low,
                merged.close,
                merged.volume,
                merged.open_interest,
            )
            if self.pending.bar_end <= bar.bar_end:
                closed.append(self.pending)
                self.pending = None
        return tuple(closed)


def resample(
    base_bars: Iterable[Bar],
    timeframe: Timeframe,
    session: SessionSpec,
    calendar: CalendarProtocol,
    policy: PartialBarPolicy = PartialBarPolicy.EMIT,
    *,
    error_memory: ErrorMemory | None = None,
) -> list[Bar]:
    """Return closed bars, omitting any still-open final bucket."""
    builder = TimeAccumulator(
        timeframe, session, calendar, policy, error_memory=error_memory
    )
    return [closed for bar in base_bars for closed in builder.consume(bar)]
