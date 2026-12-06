"""Streaming builders consume complete base bars in chronological order."""

from decimal import Decimal
from math import isfinite
from typing import Protocol

from indiabt.core.resample import Bar, CheckedBuilder, TimeAccumulator, combine
from indiabt.error_memory import ErrorMemory
from indiabt.errors import ConfigError


class BarBuilder(Protocol):
    def consume(self, bar: Bar) -> tuple[Bar, ...]:
        """Emit zero or more newly closed bars."""
        ...


class TimeBarBuilder(TimeAccumulator):
    """Use the same streaming reducer as batch resampling."""


class _ThresholdBuilder(CheckedBuilder):
    def __init__(self, threshold: float, *, error_memory: ErrorMemory | None = None):
        super().__init__(error_memory)
        if not isfinite(threshold) or threshold <= 0:
            raise ConfigError("Threshold must be finite and positive")
        self.threshold = threshold
        self.pending: Bar | None = None

    def append(self, bar: Bar) -> Bar:
        self.pending = combine(self.pending, bar) if self.pending else bar
        return self.pending


class VolumeBarBuilder(_ThresholdBuilder):
    """Keep the entire threshold-crossing base bar, including excess volume."""

    def _consume(self, bar: Bar) -> tuple[Bar, ...]:
        merged = self.append(bar)
        if merged.volume < self.threshold:
            return ()
        self.pending = None
        return (merged,)


class RangeBarBuilder(_ThresholdBuilder):
    """Close when the observed high-low range reaches the requested size."""

    def __init__(self, range_size: float, *, error_memory: ErrorMemory | None = None):
        super().__init__(range_size, error_memory=error_memory)

    def _consume(self, bar: Bar) -> tuple[Bar, ...]:
        merged = self.append(bar)
        if merged.high - merged.low < self.threshold:
            return ()
        self.pending = None
        return (merged,)


class RenkoBarBuilder(_ThresholdBuilder):
    """Close-based one-brick reversals anchored at the first open.

    Bricks from one observation share timestamps. The last receives accumulated
    volume because intrabar trade order and individual brick volumes are unknown.
    """

    def __init__(self, brick_size: float, *, error_memory: ErrorMemory | None = None):
        super().__init__(brick_size, error_memory=error_memory)

        self.size = Decimal(str(brick_size))
        self.level: Decimal | None = None

    def _consume(self, bar: Bar) -> tuple[Bar, ...]:

        merged = self.append(bar)
        if self.level is None:
            self.level = Decimal(str(bar.open))
        distance = Decimal(str(bar.close)) - self.level
        count = int(abs(distance) // self.size)
        step = self.size if distance > 0 else -self.size
        bricks = []
        for i in range(count):
            opening = float(self.level)
            self.level += step
            close = float(self.level)
            bricks.append(
                Bar(
                    merged.bar_start,
                    bar.bar_end,
                    opening,
                    max(opening, close),
                    min(opening, close),
                    close,
                    merged.volume if i == count - 1 else 0,
                    bar.open_interest,
                )
            )
        if bricks:
            self.pending = None
        return tuple(bricks)
