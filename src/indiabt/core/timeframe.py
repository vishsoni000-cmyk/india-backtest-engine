"""Session-open anchored intervals. Calendar schedules must cover whole requested periods."""

import re
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from enum import StrEnum
from functools import total_ordering
from typing import Protocol

from indiabt.errors import ConfigError, DataError

# Calendar units have variable elapsed durations. Use Gregorian cycle means for sorting.
_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "D": 86400,
    "W": 604800,
    "M": 146097 * 86400 / 4800,
}


@total_ordering
@dataclass(frozen=True)
class Timeframe:
    """Positive count and case-sensitive unit; equal nominal spans sort by unit."""

    n: int
    unit: str

    def __post_init__(self) -> None:
        if type(self.n) is not int or self.n <= 0 or self.unit not in _SECONDS:
            raise ConfigError(f"Invalid timeframe {self.n!r} {self.unit!r}")

    @classmethod
    def parse(cls, value: str) -> "Timeframe":
        match = re.fullmatch(r"([0-9]+)([smhDWM])", value)
        if not match:
            raise ConfigError(f"Invalid timeframe {value!r}")
        return cls(int(match[1]), match[2])

    def __str__(self) -> str:
        return f"{self.n}{self.unit}"

    def __lt__(self, other: "Timeframe") -> bool:
        if not isinstance(other, Timeframe):
            return NotImplemented
        return (self.n * _SECONDS[self.unit], self.unit) < (
            other.n * _SECONDS[other.unit],
            other.unit,
        )


parse = Timeframe.parse


class PartialBarPolicy(StrEnum):
    EMIT = "emit"
    DROP = "drop"
    MERGE_INTO_PREVIOUS = "merge_into_previous"


@dataclass(frozen=True)
class SessionSpec:
    """Local trading hours; an overnight session is labelled by its opening date."""

    open_time: time
    close_time: time
    timezone: tzinfo
    break_times: tuple[time, time] | None = None

    def bounds(self, day: date) -> tuple[datetime, datetime]:
        start = datetime.combine(day, self.open_time, self.timezone)
        end = datetime.combine(day, self.close_time, self.timezone)
        return start, end if end > start else end + timedelta(days=1)

    def recess(self, day: date) -> tuple[datetime, datetime] | None:
        if self.break_times is None:
            return None
        start, end = self.bounds(day)
        a, b = (datetime.combine(day, t, self.timezone) for t in self.break_times)
        if a < start:
            a += timedelta(days=1)
        if b <= a:
            b += timedelta(days=1)
        if not start <= a < b <= end:
            raise ConfigError("Session break outside trading hours")
        return a, b


class CalendarProtocol(Protocol):
    """Provide the complete sorted sessions for an inclusive date interval."""

    def trading_days(self, first: date, last: date) -> Sequence[date]: ...

    def session_block(self, day: date, n: int) -> Sequence[date]:
        """Return the anchored block of n consecutive sessions containing day."""
        ...


def _period_days(
    day: date, frame: Timeframe, calendar: CalendarProtocol
) -> Sequence[date]:
    if frame.unit == "D":
        return (day,) if frame.n == 1 else calendar.session_block(day, frame.n)
    if frame.unit == "W":
        # Ordinal 1 is Monday; align multi-week and multi-month periods to year 1.
        width = 7 * frame.n
        first = date.fromordinal(1 + (day.toordinal() - 1) // width * width)
        last = first + timedelta(days=width - 1)
    else:
        index = ((day.year - 1) * 12 + day.month - 1) // frame.n * frame.n
        y, m = divmod(index, 12)
        first = date(y + 1, m + 1, 1)
        y, m = divmod(index + frame.n, 12)
        last = date(y + 1, m + 1, 1) - timedelta(days=1)
    return calendar.trading_days(first, last)


def bucket(
    start: datetime,
    end: datetime,
    frame: Timeframe,
    session: SessionSpec,
    calendar: CalendarProtocol,
    policy: PartialBarPolicy,
) -> tuple[datetime, datetime] | None:
    """Assign a closed base interval [start,end) without splitting its OHLCV."""
    if start.utcoffset() is None or end.utcoffset() is None or end <= start:
        raise DataError("Expected increasing timezone-aware bar bounds")
    local = start.astimezone(session.timezone)
    day = local.date()
    if session.close_time <= session.open_time and local.time() < session.open_time:
        day -= timedelta(days=1)
    opening, closing = session.bounds(day)
    recess = session.recess(day)
    if not opening <= start < closing or not calendar.trading_days(day, day):
        raise DataError(f"Base bar outside trading hours at {start}")
    try:
        policy = PartialBarPolicy(policy)
    except ValueError as exc:
        raise ConfigError(f"Unknown partial-bar policy {policy!r}") from exc
    if end > closing:
        # A coarser source bar can already span several complete sessions.
        end_days = calendar.trading_days(day, end.astimezone(session.timezone).date())
        if (
            frame.unit not in "DWM"
            or start != opening
            or not any(session.bounds(d)[1] == end for d in end_days)
        ):
            raise DataError("Base bar outside session or finer target resolution")
    elif (
        recess
        and start < recess[1]
        and end > recess[0]
        and (start, end) != (opening, closing)
    ):
        raise DataError("Base bar outside trading hours during session break")
    if frame.unit in "DWM":
        days = _period_days(day, frame, calendar)
        i = bisect_left(days, day)
        if (
            i == len(days)
            or days[i] != day
            or (frame.unit == "D" and len(days) != frame.n)
        ):
            raise DataError(f"Incomplete calendar block for {day}")
        right = session.bounds(days[-1])[1]
        if end > right:
            raise DataError("Base bar straddles a calendar boundary")
        return session.bounds(days[0])[0], right
    step = timedelta(seconds=frame.n * _SECONDS[frame.unit])
    if step < end - start:
        raise DataError("Timeframe finer than base resolution")
    k = (start - opening) // step
    left = opening + k * step
    right = min(left + step, closing)
    if right - left < step:
        if policy == PartialBarPolicy.DROP:
            return None
        if policy == PartialBarPolicy.MERGE_INTO_PREVIOUS and k:
            left -= step
    elif policy == PartialBarPolicy.MERGE_INTO_PREVIOUS and closing - right < step:
        right = closing
    if end > right:
        raise DataError("Base bar straddles a timeframe boundary")
    return left, right
