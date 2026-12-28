"""THE LONG-RANGE GOAL: keep the next 3 months full at the daily rate, and have at least one video (then two, three...) for every
year out to the target -- 200 years by default. This module only COUNTS and ESTIMATES: it reads how many videos are banked
(uploaded but not yet published) and how fast they have been uploaded, and says how far along the goal is and how long it would
take. It never moves or uploads anything.

    videos needed = 3 months at the daily rate  +  years x videos-per-year
    days to go    = videos still needed / (your uploads per day - the videos that publish per day)

The second line is why upload pace matters so much: the queue publishes every day while you fill it, so only the uploads ABOVE the
publishing rate get you closer. At or below that rate the goal is never reached, and the estimate says when the queue runs out."""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
from typing import Iterable, Optional

from youtube.models import Video

DEFAULT_YEARS = 200
BUFFER_DAYS = 91  # three months
SHORTS_PER_DAY = 2
LONG_PER_DAY = 1 / 7  # full-length videos go out once a week (Fridays)


@dataclasses.dataclass(frozen=True)
class GoalProgress:
    have: int  # videos banked
    buffer_slots: int  # videos the 3-month buffer holds
    years: int  # the target
    per_year: int  # videos per year wanted after the buffer

    @property
    def needed(self) -> int:
        return self.buffer_slots + self.years * self.per_year

    @property
    def buffer_filled(self) -> int:
        return min(self.have, self.buffer_slots)

    @property
    def years_covered(self) -> int:
        """Whole years past the buffer that have their full per_year videos."""
        return min(self.years, max(0, self.have - self.buffer_slots) // self.per_year)

    @property
    def remaining(self) -> int:
        return max(0, self.needed - self.have)

    @property
    def fraction(self) -> float:
        return min(1.0, self.have / self.needed) if self.needed else 1.0


@dataclasses.dataclass(frozen=True)
class Estimate:
    pace: float  # uploads per day assumed
    days: Optional[int]  # days until the goal is reached (None = never at this pace)
    reached_on: Optional[dt.date]
    runs_out_on: Optional[dt.date]  # when the banked videos run out, if the pace is below the publishing rate


@dataclasses.dataclass(frozen=True)
class UploadPace:
    total: int
    last_30_days: float  # uploads per day over the last 30 days
    active: float  # uploads per day between your first and last recorded upload
    first: Optional[dt.date]
    last: Optional[dt.date]


def progress(have: int, per_day: float, years: int = DEFAULT_YEARS, per_year: int = 1, buffer_days: int = BUFFER_DAYS) -> GoalProgress:
    return GoalProgress(have=have, buffer_slots=round(buffer_days * per_day), years=years, per_year=per_year)


def estimate(p: GoalProgress, pace: float, per_day: float, today: dt.date) -> Estimate:
    """How long the goal takes at `pace` uploads a day while `per_day` videos publish every day."""
    if p.remaining == 0:
        return Estimate(pace, 0, today, None)
    net = pace - per_day
    if net > 1e-9:
        days = math.ceil(p.remaining / net)
        return Estimate(pace, days, _add_days(today, days), None)
    runs_out = _add_days(today, int(p.have / -net)) if net < -1e-9 else None
    return Estimate(pace, None, None, runs_out)


def _add_days(day: dt.date, days: int) -> Optional[dt.date]:
    try:
        return day + dt.timedelta(days=days)
    except OverflowError:
        return None


def upload_pace(times: Iterable[dt.datetime], now: dt.datetime) -> UploadPace:
    """`times`: when each successful upload happened (timezone-aware)."""
    ts = sorted(times)
    if not ts:
        return UploadPace(0, 0.0, 0.0, None, None)
    recent = sum(1 for t in ts if dt.timedelta(0) <= now - t < dt.timedelta(days=30))
    first, last = ts[0].astimezone().date(), ts[-1].astimezone().date()
    return UploadPace(len(ts), recent / 30, len(ts) / ((last - first).days + 1), first, last)


def banked(videos: Iterable[Video], now: dt.datetime) -> tuple[int, int]:
    """(Shorts, full-length videos) uploaded and still waiting to publish. Published ones no longer count, even if the saved
    copy of the schedule has not caught up yet."""
    shorts = longs = 0
    for v in videos:
        if not v.is_scheduled or v.publish_at is None or v.publish_at <= now:
            continue
        if v.is_short:
            shorts += 1
        else:
            longs += 1
    return shorts, longs


def describe_span(days: int) -> str:
    """'3 days', 'about 6 weeks', 'about 2 months', 'about 1 year 4 months', 'about 36 years'."""
    if days <= 14:
        return f"{days} day{'' if days == 1 else 's'}"
    if days < 70:
        return f"about {round(days / 7)} weeks"
    months = round(days / 30.44)
    if months < 12:
        return f"about {months} months"
    years, rest = divmod(months, 12)
    text = f"about {years} year{'' if years == 1 else 's'}"
    if rest and years < 5:
        text += f" {rest} month{'' if rest == 1 else 's'}"
    return text
