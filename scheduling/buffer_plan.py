"""THE 3-MONTH PLAN: keep the next 3 months full, and spread everything banked beyond that over the years to come.

  * Shorts fill every day of the next 3 months at the daily rate; full-length videos fill every Friday of those 3 months.
  * Videos beyond that go out at a yearly rate, one a year first (2028, 2029, 2030...). When there are more videos than years up
    to the target, it becomes two a year, then three.
  * The order is always the queue order (the codes), never the dates. Shorts and full-length videos each have their own.
  * As days pass, the next videos in line are pulled forward into the 3 months, so it stays full.

Pure apart from register_new() (which only adds to the local ledgers): nothing here talks to YouTube."""
from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
from typing import Iterable, Iterator, Optional

from data.queue_order import LongVideoOrderStore, QueueOrderStore
from scheduling import daily_frequency as df
from scheduling.engine import Assignment, ScheduleResult
from scheduling.queue_registration import append_new_uploads, plan_registration
from youtube.models import Video

SHORT, LONG = "short", "long"
BUFFER_DAYS = 91  # three months
FRIDAY = 4


@dataclasses.dataclass(frozen=True)
class Lane:
    """The rhythm of one kind of video."""
    kind: str
    times: tuple  # times of day used inside the 3 months (the first is used beyond them)
    per_year: int
    last_year: int  # the target year
    weekday: Optional[int] = None  # None = every day


@dataclasses.dataclass
class Row:
    kind: str
    code: str
    seq: int
    video_id: str
    title: str
    old: dt.datetime
    new: dt.datetime
    in_buffer: bool

    @property
    def changed(self) -> bool:
        return self.old.astimezone() != self.new.astimezone()


@dataclasses.dataclass
class LaneSummary:
    total: int = 0
    in_buffer: int = 0
    capacity: int = 0  # slots in the 3 months
    beyond: int = 0
    first_year: Optional[int] = None
    last_year: Optional[int] = None


@dataclasses.dataclass
class Plan:
    rows: list
    errors: list
    lanes: dict

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def changed_rows(self) -> list:
        return [r for r in self.rows if r.changed]

    def signature(self) -> tuple:
        return tuple((r.video_id, r.new.astimezone().isoformat()) for r in self.rows)

    def to_result(self) -> ScheduleResult:
        """Only what changes, soonest-mattering first (the earlier of its old and new time): if the day's YouTube allowance runs
        out part-way, everything due before the stopping point is already right. See FrequencyPlan.to_result()."""
        ordered = sorted(self.changed_rows, key=lambda r: (min(r.old.astimezone(), r.new.astimezone()), r.kind, r.seq))
        return ScheduleResult(assignments=[Assignment(video_id=r.video_id, title=r.title, old_publish_at=r.old, new_publish_at=r.new) for r in ordered])


def _at(day: dt.date, t: dt.time) -> dt.datetime:
    return dt.datetime.combine(day, t).astimezone()


def _minute(t: dt.datetime) -> tuple:
    local = t.astimezone()
    return (local.year, local.month, local.day, local.hour, local.minute)


def horizon(now: dt.datetime) -> dt.date:
    """The last day of the 3 months."""
    return now.astimezone().date() + dt.timedelta(days=BUFFER_DAYS)


def buffer_slots(lane: Lane, now: dt.datetime, blocked: set) -> list:
    today = now.astimezone().date()
    out = []
    for offset in range(BUFFER_DAYS + 1):
        day = today + dt.timedelta(days=offset)
        if lane.weekday is not None and day.weekday() != lane.weekday:
            continue
        for t in lane.times:
            slot = _at(day, t)
            if slot > now + df.SAFETY_BUFFER and _minute(slot) not in blocked:
                out.append(slot)
    return out


def per_year_counts(lane: Lane, beyond: int, now: dt.datetime):
    """How many videos each year beyond the 3 months takes, as a function of its position (0 = the first year). The chosen number
    a year while that fits before the target year. Once it does not, EVERY year up to the target keeps its share and the earliest
    years take one more each: one a year first, then a second, then a third."""
    years = max(1, lane.last_year - horizon(now).year)
    if beyond <= lane.per_year * years:
        return lambda _index: lane.per_year
    base, extra = divmod(beyond, years)
    return lambda index: base + 1 if index < extra else base


def long_slots(lane: Lane, now: dt.datetime, beyond: int) -> Iterator[dt.datetime]:
    """The slots beyond the 3 months, when `beyond` videos need one: calendar years starting with the first that begins after the
    3 months, each one's videos evenly spaced from 1 January. Calendar years keep the dates still: they do not creep forward a day
    every day."""
    count_for = per_year_counts(lane, beyond, now)
    first = horizon(now).year + 1
    for year in range(first, 3000):
        count = count_for(year - first)
        for j in range(count):
            day = dt.date(year, 1, 1) + dt.timedelta(days=j * 365 // count)
            if lane.weekday is not None:
                day += dt.timedelta(days=(lane.weekday - day.weekday()) % 7)
            yield _at(day, lane.times[0])


def lay_out(videos: list, lane: Lane, now: dt.datetime, blocked: set, relay: bool = True) -> list:
    """(video, new time, inside the 3 months) for `videos`, which must already be in queue order. relay=False leaves a video
    beyond the 3 months where it is as long as that keeps the order -- re-spreading them all every day would spend the whole of
    YouTube's daily allowance on years nobody is near."""
    slots = buffer_slots(lane, now, blocked)
    out = [(v, slot, True) for v, slot in zip(videos, slots)]
    tail = videos[len(slots):]
    if not tail:
        return out
    ideal = long_slots(lane, now, len(tail))
    end = horizon(now)
    previous = out[-1][1] if out else now
    for v in tail:
        current = v.publish_at.astimezone()
        if not relay and current.date() > end and current > previous:
            new = current
        else:
            new = next(s for s in ideal if s > previous and _minute(s) not in blocked)
        out.append((v, new, False))
        previous = new
    return out


def register_new(videos: Iterable[Video], shorts: QueueOrderStore, longs: LongVideoOrderStore) -> int:
    """Gives a place at the end of its queue to every scheduled video that is clearly new. (An older Short with no place needs
    your decision and is left for the Daily Upload Frequency tab.)"""
    videos = list(videos)
    n = append_new_uploads(shorts, plan_registration(shorts, videos)) if shorts.is_adopted else 0
    new = [v for v in videos if v.is_scheduled and not v.is_short and v.publish_at and not longs.has(v.video_id)]
    for v in sorted(new, key=lambda v: v.published_at or v.publish_at):
        if longs.append(v.video_id, v.title, "added to the full-length queue", description=v.description) is not None:
            n += 1
    return n


def make_lanes(times: Iterable[dt.time], friday_time: dt.time, per_year: int, years: int, now: dt.datetime) -> tuple[Lane, Lane]:
    last_year = now.astimezone().year + years
    return (Lane(SHORT, tuple(times), per_year, last_year), Lane(LONG, (friday_time,), per_year, last_year, FRIDAY))


def build_plan(videos: Iterable[Video], shorts: QueueOrderStore, longs: LongVideoOrderStore, short_lane: Lane, long_lane: Lane,
               now: dt.datetime, relay: bool = True) -> Plan:
    videos = list(videos)
    snap = df.build_queue(videos, shorts, now)
    soon = now + df.SAFETY_BUFFER
    scheduled_long = [v for v in videos if v.is_scheduled and not v.is_short and v.publish_at and v.publish_at > now]
    locked_long = [v for v in scheduled_long if v.publish_at <= soon]
    movable_long = [v for v in scheduled_long if v.publish_at > soon]
    long_queue = sorted((v for v in movable_long if longs.has(v.video_id)), key=lambda v: longs.seq_of(v.video_id))

    errors = []
    if not shorts.is_adopted:
        errors.append("The queue order has not been recorded yet. Record it on the Daily Upload Frequency tab first.")
    elif snap.unregistered:
        errors.append(f"{len(snap.unregistered)} scheduled Short(s) have no place in the queue order yet. Settle them on the Daily Upload Frequency tab first.")
    errors += list(snap.registry_problems) + list(longs.integrity_problems())
    if len(long_queue) != len(movable_long):
        errors.append(f"{len(movable_long) - len(long_queue)} scheduled full-length video(s) have no place in their queue yet.")

    blocked = {_minute(v.publish_at) for v in (*snap.locked, *locked_long)}
    laid_long = lay_out(long_queue, long_lane, now, blocked, relay)
    laid_short = lay_out(snap.queue, short_lane, now, blocked | {_minute(t) for _v, t, _b in laid_long}, relay)

    rows, lanes = [], {}
    for lane, store, laid in ((short_lane, shorts, laid_short), (long_lane, longs, laid_long)):
        mine = [Row(lane.kind, store.code_of(v.video_id), store.seq_of(v.video_id), v.video_id, v.title, v.publish_at, new, inside)
                for v, new, inside in laid]
        beyond = [r for r in mine if not r.in_buffer]
        lanes[lane.kind] = LaneSummary(
            total=len(mine), in_buffer=len(mine) - len(beyond), capacity=len(buffer_slots(lane, now, blocked)), beyond=len(beyond),
            first_year=beyond[0].new.astimezone().year if beyond else None, last_year=beyond[-1].new.astimezone().year if beyond else None)
        if any(not a.new < b.new for a, b in zip(mine, mine[1:])):
            errors.append("The new dates would not keep the queue order.")
        rows += mine

    times = [_minute(r.new) for r in rows]
    if len(set(times)) != len(times) or blocked & set(times):
        errors.append("Two videos would publish at the very same minute.")
    if any(r.new <= soon for r in rows):
        errors.append("A new time is not far enough in the future.")
    return Plan(rows, errors, lanes)


def next_upload_slot(videos: Iterable[Video], lane: Lane, now: dt.datetime) -> tuple[dt.datetime, bool]:
    """Where a new upload of this kind goes: the first plan slot after EVERY video of its kind already scheduled, so it can never
    publish ahead of one uploaded before it. Returns (time, inside the 3 months)."""
    videos = list(videos)
    mine = [v.publish_at for v in videos if v.is_scheduled and v.publish_at and v.publish_at > now and v.is_short == (lane.kind == SHORT)]
    latest = max(mine, default=now)
    beyond = 1 + sum(1 for t in mine if t.astimezone().date() > horizon(now))
    taken = {_minute(v.publish_at) for v in videos if v.publish_at}
    for slot in itertools.chain(buffer_slots(lane, now, taken), long_slots(lane, now, beyond)):
        if slot > latest and _minute(slot) not in taken:
            return slot, slot.astimezone().date() <= horizon(now)
    raise ValueError("No free slot could be found.")
