"""Intent-only example plugins for three different decision shapes."""

from indiabt.core.timeframe import Timeframe
from indiabt.strategy.base import (
    Context,
    OrderIntent,
    Parameter,
    Strategy,
    StrategySpec,
)
from indiabt.strategy.registry import register_strategy

FRAME = Timeframe.parse("15m")


class Demo(Strategy):
    universe = ""

    def __init__(self, quantity: int):
        self.quantity = quantity

    @classmethod
    def spec(cls) -> StrategySpec:
        return StrategySpec(
            cls.__name__,
            "1",
            cls.universe,
            (FRAME,),
            (),
            (Parameter("quantity", int, 1, 1, 10, 1, True),),
        )

    def intent(self, symbol: str, buy: bool) -> OrderIntent:
        return OrderIntent(
            instrument_id=symbol, side="buy" if buy else "sell", quantity=self.quantity
        )


@register_strategy("fixture-trend")
class Trend(Demo):
    universe = "A"

    def on_bar(self, ctx: Context, event: object) -> list[OrderIntent]:
        rows = ctx.feed["A"][FRAME]
        return (
            [self.intent("A", rows[-1].close > rows[-2].close)]
            if len(rows) >= 2
            else []
        )


@register_strategy("fixture-spread")
class Spread(Demo):
    universe = "A,B"

    def on_bar(self, ctx: Context, event: object) -> list[OrderIntent]:
        a, b = (ctx.feed[s][FRAME] for s in ("A", "B"))
        if not a or not b:
            return []
        buy = a[-1].close < b[-1].close
        return [self.intent("A", buy), self.intent("B", not buy)]


@register_strategy("fixture-rank")
class Rank(Demo):
    universe = "*"

    def on_bar(self, ctx: Context, event: object) -> list[OrderIntent]:
        ranked = sorted(
            (frames[FRAME][-1].close, symbol)
            for symbol, frames in ctx.feed.items()
            if frames[FRAME]
        )
        return [self.intent(ranked[-1][1], True)] if ranked else []
