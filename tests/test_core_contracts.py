"""Closed-bar, calendar, streaming and point-in-time contract tests."""

import itertools
from dataclasses import replace
from datetime import date, time, timedelta
from random import Random
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from fixtures.strategies import FRAME, Trend

from indiabt.core.barbuilders import (
    RangeBarBuilder,
    RenkoBarBuilder,
    TimeBarBuilder,
    VolumeBarBuilder,
)
from indiabt.core.mtf import MultiTimeframeFeed
from indiabt.core.resample import Bar, resample
from indiabt.core.timeframe import PartialBarPolicy, SessionSpec, Timeframe, parse
from indiabt.error_memory import ErrorMemory
from indiabt.errors import ConfigError, DataError, LookaheadError, ValidationError
from indiabt.strategy.base import Context, OrderIntent, TargetPosition
from indiabt.strategy.registry import get_strategy, list_strategies, register_strategy

ZONE = ZoneInfo("Asia/Kolkata")
SESSION = SessionSpec(time(9, 15), time(15, 30), ZONE)
DAY = date(2025, 1, 30)
MINUTE = timedelta(minutes=1)


class Calendar:
    def trading_days(self, first, last):
        return [
            d
            for i in range((last - first).days + 1)
            if (d := first + timedelta(days=i)).weekday() < 5 and d != date(2025, 1, 31)
        ]

    def session_block(self, day, n):
        days = self.trading_days(date(2025, 1, 1), date(2025, 12, 31))
        i = days.index(day) // n * n
        return days[i : i + n]


CAL = Calendar()


def samples(day=DAY, session=SESSION):
    start, end = session.bounds(day)
    rng = Random(91)
    bars = []
    while start < end:
        price = rng.uniform(95, 105)
        bars.append(
            Bar(
                start,
                start + MINUTE,
                price,
                price + 1,
                price - 1,
                price + 0.5,
                rng.randint(0, 30),
                len(bars),
            )
        )
        start += MINUTE
    return bars


@pytest.mark.parametrize("value", ["1s", "75m", "2h", "1D", "1W", "1M"])
def test_roundtrip(value):
    assert {parse(value): str(parse(value))}[Timeframe.parse(value)] == value
    assert parse("1m") < parse("2h") < parse("1M")


@pytest.mark.parametrize("value", ["0m", "-2h", "1d", "2Y", "m"])
def test_invalid_timeframe(value):
    with pytest.raises(ConfigError):
        parse(value)


@pytest.mark.parametrize(
    ("frame", "policy", "durations"),
    [
        ("75m", "emit", [75] * 5),
        ("45m", "drop", [45] * 8),
        ("45m", "emit", [45] * 8 + [15]),
        ("45m", "merge_into_previous", [45] * 7 + [60]),
    ],
)
def test_partial(frame, policy, durations):
    rows = samples()
    bars = resample(rows, parse(frame), SESSION, CAL, policy)
    assert bars[0].bar_start == rows[0].bar_start
    assert [(b.bar_end - b.bar_start) / MINUTE for b in bars] == durations
    assert all(x.bar_end == y.bar_start for x, y in itertools.pairwise(bars))
    if policy == "merge_into_previous":
        assert len(resample(rows[:-1], parse(frame), SESSION, CAL, policy)) == 7


def test_evening_session_break_and_short_day():
    session = SessionSpec(time(9), time(23, 30), ZONE, (time(12), time(13)))
    rows = samples(session=session)
    with pytest.raises(DataError, match="outside"):
        resample(rows, parse("2h"), session, CAL)
    rows = [b for b in rows if not time(12) <= b.bar_start.time() < time(13)]
    bars = resample(rows, parse("2h"), session, CAL)
    assert bars[-1].bar_end.time() == time(23, 30)
    assert bars[2].bar_start.time() == time(13)
    short = replace(SESSION, close_time=time(10))
    assert (
        len(
            resample(
                samples(session=short),
                parse("2h"),
                short,
                CAL,
                PartialBarPolicy.MERGE_INTO_PREVIOUS,
            )
        )
        == 1
    )


@pytest.mark.parametrize("frame", ["1W", "1M"])
def test_calendar_holiday(frame):
    days = CAL.trading_days(date(2025, 1, 1), DAY)
    rows = [Bar(*SESSION.bounds(d), 1, 3, 0, 2, 1) for d in days]
    bars = resample(rows, parse(frame), SESSION, CAL)
    assert bars[-1].bar_end == SESSION.bounds(DAY)[1]
    assert bars[-1].volume == (4 if frame == "1W" else len(days))
    with pytest.raises(DataError, match="outside"):
        resample(samples(date(2025, 1, 31)), parse(frame), SESSION, CAL)


def test_multi_session_blocks():
    rows = [
        Bar(*SESSION.bounds(d), 1, 3, 0, 2, 1)
        for d in CAL.trading_days(date(2025, 1, 1), date(2025, 1, 6))
    ]
    assert [b.volume for b in resample(rows, parse("2D"), SESSION, CAL)] == [2, 2]
    for frame in ("2W", "2M"):
        assert resample(rows[:1], parse(frame), SESSION, CAL) == []


def test_pandas_reference():
    rows = samples()
    data = pd.DataFrame(
        [
            {
                k: getattr(b, k)
                for k in ("open", "high", "low", "close", "volume", "open_interest")
            }
            for b in rows
        ],
        index=[b.bar_start for b in rows],
    )
    expected = data.resample("37min", origin=data.index[0]).agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
            "open_interest": "last",
        }
    )
    actual = resample(rows, parse("37m"), SESSION, CAL)
    assert len(actual) == len(expected)
    for b, (start, prices) in zip(actual, expected.iterrows(), strict=True):
        assert b.bar_start == start
        assert b.bar_end == min(start + 37 * MINUTE, rows[-1].bar_end)
        assert [b.open, b.high, b.low, b.close, b.volume, b.open_interest] == list(
            prices
        )


def test_feed_boundaries_and_empty():
    rows = samples()
    daily = parse("1D")
    feed = MultiTimeframeFeed(rows, [FRAME, daily], SESSION, CAL)
    for index in (13, 14, 373, 374):
        view = feed.at(rows[index].bar_end)
        assert len(view[FRAME]) == (index + 1) // 15
        assert len(view[daily]) == int(index == 374)
    assert resample([], FRAME, SESSION, CAL) == []


def test_base_cannot_be_split_or_reordered():
    rows = samples()
    with pytest.raises(DataError, match="finer"):
        resample(rows, parse("30s"), SESSION, CAL)
    with pytest.raises(DataError, match="straddles"):
        resample(rows, parse("90s"), SESSION, CAL)
    with pytest.raises(DataError, match="overlap"):
        resample(rows[:2][::-1], FRAME, SESSION, CAL)


def test_streaming_builders():
    rows = samples()[:3]
    a, b, c = [
        replace(row, open=10, low=10, high=h, close=h, volume=3)
        for row, h in zip(rows, [10.1, 10.2, 10.5])
    ]
    for builder in (VolumeBarBuilder(8), RangeBarBuilder(0.4)):
        assert builder.consume(a) == builder.consume(b) == ()
        (bar,) = builder.consume(c)
        assert (bar.bar_start, bar.bar_end, bar.volume, bar.close) == (
            a.bar_start,
            c.bar_end,
            9,
            10.5,
        )
    builder = RenkoBarBuilder(0.2)
    assert builder.consume(a) == ()
    assert [(v.close, v.volume) for v in builder.consume(b)] == [(10.2, 6)]
    assert [v.close for v in builder.consume(c)] == [10.4]
    reverse = replace(c, bar_start=c.bar_end, bar_end=c.bar_end + MINUTE, close=10)
    assert [v.close for v in builder.consume(reverse)] == [10.2, 10]
    builder = TimeBarBuilder(parse("2m"), SESSION, CAL)
    assert [v for r in rows for v in builder.consume(r)] == resample(
        rows, parse("2m"), SESSION, CAL
    )


@pytest.mark.parametrize(
    "builder", [VolumeBarBuilder, RangeBarBuilder, RenkoBarBuilder]
)
def test_invalid_threshold(builder):
    with pytest.raises(ConfigError):
        builder(0)


def test_registry_context_and_demos():
    rows = samples()[:30]
    t = rows[-1].bar_end
    frames = MultiTimeframeFeed(rows, [FRAME], SESSION, CAL).at(t)
    metadata = {"A": {"exchange": "NSE"}}
    ctx = Context(
        t, {symbol: frames for symbol in ("A", "B", "C")}, {}, 1000, (), metadata
    )
    metadata["A"]["exchange"] = "changed"
    assert ctx.instrument_metadata("A")["exchange"] == "NSE"
    with pytest.raises(TypeError):
        ctx.feed["A"][FRAME] = ()
    with pytest.raises(LookaheadError):
        replace(ctx, current_time=t - MINUTE)
    with pytest.raises(ConfigError, match="Duplicate"):
        register_strategy("fixture-trend")(Trend)
    with pytest.raises(ConfigError):
        get_strategy("fixture-trend", {"quantity": 20})
    for name, count in (("trend", 1), ("spread", 2), ("rank", 1)):
        key = f"fixture-{name}"
        assert key in list_strategies()
        strategy = get_strategy(key, {"quantity": 3})
        assert strategy.on_timer(ctx, t) is strategy.on_expiry(ctx, t) is None
        intents = strategy.on_bar(ctx, t)
        assert len(intents) == count
        assert all(isinstance(o, OrderIntent) and o.quantity == 3 for o in intents)
        if name == "spread":
            assert {o.side for o in intents} == {"buy", "sell"}


def test_order_contracts():
    assert (
        TargetPosition(instrument_id="A", side="buy", target_quantity=0).target_quantity
        == 0
    )
    with pytest.raises(ValidationError):
        OrderIntent(instrument_id="A", side="buy", quantity=1, order_type="limit")


def test_anomaly_recorded_and_builder_can_continue(tmp_path):
    memory = ErrorMemory(tmp_path / "anomalies.json")
    builder = VolumeBarBuilder(1, error_memory=memory)
    first, second = samples()[:2]
    builder.consume(first)
    with pytest.raises(DataError):
        builder.consume(first)
    assert memory.top_recurring(1)[0]["count"] == 1
    assert builder.consume(second)[0].bar_end == second.bar_end


def test_weekly_base_to_month_and_finer_rejection():
    rows = [
        Bar(*SESSION.bounds(day), 1, 2, 0, 1, 10)
        for day in CAL.trading_days(date(2025, 1, 6), DAY)
    ]
    weeks = resample(rows, parse("1W"), SESSION, CAL)
    assert resample(weeks, parse("1M"), SESSION, CAL)[0].volume == len(rows) * 10
    with pytest.raises(DataError):
        resample(weeks, parse("1D"), SESSION, CAL)
