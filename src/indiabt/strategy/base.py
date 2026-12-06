"""Public contracts for point-in-time strategy plugins."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from math import isfinite
from types import MappingProxyType
from typing import Literal, Protocol

from indiabt.core.resample import Bar
from indiabt.core.timeframe import Timeframe
from indiabt.errors import ConfigError, LookaheadError, ValidationError

Scalar = str | int | float | bool | None


@dataclass(frozen=True)
class Parameter:
    name: str
    type: type
    default: Scalar
    min: float | None = None
    max: float | None = None
    step: float | None = None
    tunable: bool = False

    def validate(self, value: Scalar) -> None:
        if type(value) is not self.type:
            raise ConfigError(f"Wrong type for parameter {self.name}")
        if self.min is not None or self.max is not None:
            if not isinstance(value, (int, float)) or not isfinite(value):
                raise ConfigError(f"Expected numeric parameter {self.name}")
            if (self.min is not None and value < self.min) or (
                self.max is not None and value > self.max
            ):
                raise ConfigError(f"Parameter {self.name} outside bounds")

    def __post_init__(self) -> None:
        self.validate(self.default)
        if self.step is not None and (not isfinite(self.step) or self.step <= 0):
            raise ConfigError("Parameter step must be positive")


@dataclass(frozen=True)
class StrategySpec:
    id: str
    version: str
    universe_selector: str
    required_timeframes: tuple[Timeframe, ...]
    required_features: tuple[str, ...]
    parameters: tuple[Parameter, ...] = ()


@dataclass(frozen=True)
class Bracket:
    stop: float | None = None
    target: float | None = None
    trail: float | None = None


@dataclass(frozen=True, kw_only=True)
class _Instruction:
    instrument_id: str
    side: Literal["buy", "sell"]
    order_type: Literal["market", "limit", "stop", "stop_limit"] = "market"
    limit_price: float | None = None
    stop_price: float | None = None
    time_in_force: str = "day"
    leg_id: str | None = None
    tag: str | None = None
    bracket: Bracket | None = None

    def __post_init__(self) -> None:
        if not self.instrument_id or self.side not in ("buy", "sell"):
            raise ValidationError("Invalid instrument or side")
        if self.order_type not in ("market", "limit", "stop", "stop_limit"):
            raise ValidationError("Unknown order type")
        for price, required in (
            (self.limit_price, self.order_type in ("limit", "stop_limit")),
            (self.stop_price, self.order_type in ("stop", "stop_limit")),
        ):
            if (price is not None) != required or (
                price is not None and not isfinite(price)
            ):
                raise ValidationError(f"Invalid price for {self.order_type} order")


@dataclass(frozen=True, kw_only=True)
class OrderIntent(_Instruction):
    quantity: float

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isfinite(self.quantity) or self.quantity <= 0:
            raise ValidationError("Order quantity must be positive")


@dataclass(frozen=True, kw_only=True)
class TargetPosition(_Instruction):
    """Unsigned desired position magnitude; side specifies long or short."""

    target_quantity: float

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isfinite(self.target_quantity) or self.target_quantity < 0:
            raise ValidationError("Target quantity must be nonnegative")


@dataclass(frozen=True, slots=True)
class Context:
    """Caller supplies account and metadata snapshots effective at current_time."""

    current_time: datetime
    feed: Mapping[str, Mapping[Timeframe, tuple[Bar, ...]]]
    positions: Mapping[str, float]
    cash: float
    open_orders: tuple[OrderIntent, ...]
    metadata: Mapping[str, Mapping[str, Scalar]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.current_time.utcoffset() is None:
            raise ValidationError("Context requires a timezone-aware timestamp")
        snapshots = {}
        for symbol, frames in self.feed.items():
            snapshot = {key: tuple(rows) for key, rows in frames.items()}
            if any(
                bar.bar_end > self.current_time
                for rows in snapshot.values()
                for bar in rows
            ):
                raise LookaheadError("Context contains a future bar")
            snapshots[symbol] = MappingProxyType(snapshot)
        metadata = {}
        for symbol, values in self.metadata.items():
            if any(
                type(v) not in (str, int, float, bool, type(None))
                for v in values.values()
            ):
                raise ValidationError("Instrument metadata values must be scalar")
            metadata[symbol] = MappingProxyType(dict(values))
        object.__setattr__(self, "metadata", MappingProxyType(metadata))
        object.__setattr__(self, "feed", MappingProxyType(snapshots))
        object.__setattr__(self, "positions", MappingProxyType(dict(self.positions)))
        object.__setattr__(self, "open_orders", tuple(self.open_orders))

    def instrument_metadata(self, instrument_id: str) -> Mapping[str, Scalar]:
        return self.metadata[instrument_id]


class Strategy(Protocol):
    @classmethod
    def spec(cls) -> StrategySpec: ...

    def on_start(self, ctx: Context) -> None: ...
    def on_bar(
        self, ctx: Context, event: object
    ) -> list[OrderIntent | TargetPosition]: ...
    def on_fill(self, ctx: Context, fill: object) -> None: ...
    def on_end(self, ctx: Context) -> None: ...

    def on_timer(self, ctx: Context, event: object) -> None:
        """Optional timer callback."""

    def on_expiry(self, ctx: Context, event: object) -> None:
        """Optional contract expiry callback."""
