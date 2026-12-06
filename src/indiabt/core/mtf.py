"""Immutable, bounded views of a single base series at multiple resolutions."""

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from datetime import datetime
from types import MappingProxyType

from indiabt.core.resample import Bar, TimeAccumulator
from indiabt.core.timeframe import (
    CalendarProtocol,
    PartialBarPolicy,
    SessionSpec,
    Timeframe,
)
from indiabt.error_memory import ErrorMemory
from indiabt.errors import DataError


class MultiTimeframeFeed:
    def __init__(
        self,
        base_bars: Iterable[Bar],
        timeframes: Iterable[Timeframe],
        session: SessionSpec,
        calendar: CalendarProtocol,
        policy: PartialBarPolicy = PartialBarPolicy.EMIT,
        *,
        error_memory: ErrorMemory | None = None,
    ):
        self._base = tuple(base_bars)
        self._series: dict[Timeframe, tuple[list[datetime], list[Bar]]] = {}
        for frame in dict.fromkeys(timeframes):
            builder = TimeAccumulator(
                frame, session, calendar, policy, error_memory=error_memory
            )
            available, bars = [], []
            for base in self._base:
                for closed in builder.consume(base):
                    available.append(base.bar_end)
                    bars.append(closed)
            self._series[frame] = available, bars

    def at(self, t: datetime) -> Mapping[Timeframe, tuple[Bar, ...]]:
        """Return a detached snapshot with no reference to future observations."""
        if t.utcoffset() is None:
            raise DataError("Decision time requires a timezone")
        return MappingProxyType(
            {
                frame: tuple(bars[: bisect_right(times, t)])
                for frame, (times, bars) in self._series.items()
            }
        )
