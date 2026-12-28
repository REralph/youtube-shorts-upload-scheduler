"""THE 200-YEAR GOAL panel at the top of the Upload page: a progress bar, one line saying how far there is to go at your upload
pace, and (behind Details) the breakdown, what different daily upload rates would mean, and the target settings. It only counts
and estimates (scheduling/goal.py) -- nothing here uploads, moves or reschedules anything."""
from __future__ import annotations

import datetime as dt
from typing import Optional

import customtkinter as ctk

from data import diagnostics
from data.goal_settings import PER_YEAR_CHOICES, YEAR_CHOICES, GoalSettings
from data.plan_settings import PlanSettings
from data.upload_activity import STATUS_DONE, STATUS_UPLOAD_COMPLETE, STATUS_VERIFIED, STATUS_VERIFYING, UploadActivityLog
from scheduling import goal
from ui.app_state import AppState
from ui.widgets.dev_tag import DevTag

MUTED = "#888888"
GOOD = "#7fd17f"
WARN = "#e0a04a"
UPLOADED_STATUSES = (STATUS_VERIFIED, STATUS_DONE, STATUS_UPLOAD_COMPLETE, STATUS_VERIFYING)
RECHECK_MS = 60 * 60 * 1000  # the queue publishes as days pass, so the numbers are worked out again every hour


def _now() -> dt.datetime:
    """The one place this panel reads the clock (tests replace it)."""
    return dt.datetime.now(dt.timezone.utc)


def _date(d: Optional[dt.date]) -> str:
    return f"{d.day} {d:%b %Y}" if d else "a very long time from now"


class GoalPanel(ctk.CTkFrame):
    def __init__(self, master, state: AppState, **kwargs):
        kwargs.setdefault("fg_color", "#1a1a1a")
        kwargs.setdefault("corner_radius", 8)
        super().__init__(master, **kwargs)
        self.state = state
        self.settings = GoalSettings.load()
        self._per_day = goal.SHORTS_PER_DAY

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(10, 0))
        self.title_label = ctk.CTkLabel(top, text="", font=ctk.CTkFont(size=13, weight="bold"))
        self.title_label.pack(side="left")
        DevTag(top, state, "0.9.8").show(side="left", padx=(6, 0))
        self.toggle_btn = ctk.CTkButton(top, text="", width=88, height=22, fg_color="transparent", border_width=1,
                                        font=ctk.CTkFont(size=10), command=self._toggle)
        self.toggle_btn.pack(side="right")
        DevTag(top, state, "0.9.8.3").show(side="right", padx=(0, 6))
        self.percent_label = ctk.CTkLabel(top, text="", width=52, anchor="e", font=ctk.CTkFont(size=13, weight="bold"))
        self.percent_label.pack(side="right", padx=(0, 10))
        self.bar = ctk.CTkProgressBar(top, height=12)
        self.bar.pack(side="left", fill="x", expand=True, padx=12)
        DevTag(top, state, "0.9.8.1").show(side="left", padx=(0, 6))

        self.summary_label = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=1000, font=ctk.CTkFont(size=12))
        self.summary_label.pack(fill="x", padx=14, pady=(4, 8))
        DevTag(self, state, "0.9.8.2").show(anchor="w", padx=14)

        self.details = ctk.CTkFrame(self, fg_color="transparent")
        self.breakdown_label = ctk.CTkLabel(self.details, text="", anchor="w", justify="left", wraplength=1000, font=ctk.CTkFont(size=12))
        self.breakdown_label.pack(fill="x")
        self.what_if_label = ctk.CTkLabel(self.details, text="", anchor="w", justify="left", font=ctk.CTkFont(family="Consolas", size=12))
        self.what_if_label.pack(fill="x", pady=(8, 0))

        what_if_row = ctk.CTkFrame(self.details, fg_color="transparent")
        what_if_row.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(what_if_row, text="If I upload", font=ctk.CTkFont(size=12)).pack(side="left")
        self.rate_var = ctk.StringVar(value="")
        self.rate_entry = ctk.CTkEntry(what_if_row, textvariable=self.rate_var, width=56, height=24)
        self.rate_entry.pack(side="left", padx=6)
        ctk.CTkLabel(what_if_row, text="a day:", font=ctk.CTkFont(size=12)).pack(side="left")
        self.rate_result_label = ctk.CTkLabel(what_if_row, text="", text_color=MUTED, anchor="w", font=ctk.CTkFont(size=12))
        self.rate_result_label.pack(side="left", padx=(8, 0))
        DevTag(what_if_row, state, "0.9.8.4").show(side="left", padx=(8, 0))
        self.rate_var.trace_add("write", lambda *_a: self._update_rate_result())

        settings_row = ctk.CTkFrame(self.details, fg_color="transparent")
        settings_row.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(settings_row, text="Target", font=ctk.CTkFont(size=12)).pack(side="left")
        self.years_btn = ctk.CTkSegmentedButton(settings_row, values=[f"{y} years" for y in YEAR_CHOICES], command=self._set_years)
        self.years_btn.set(f"{self.settings.years} years")
        self.years_btn.pack(side="left", padx=(8, 18))
        ctk.CTkLabel(settings_row, text="Videos per year after the 3 months", font=ctk.CTkFont(size=12)).pack(side="left")
        self.per_year_btn = ctk.CTkSegmentedButton(settings_row, values=[str(n) for n in PER_YEAR_CHOICES], command=self._set_per_year)
        self.per_year_btn.set(str(self.settings.per_year))
        self.per_year_btn.pack(side="left", padx=(8, 0))
        DevTag(settings_row, state, "0.9.8.5").show(side="left", padx=(8, 0))

        self.note_label = ctk.CTkLabel(self.details, text="", anchor="w", justify="left", wraplength=1000,
                                       text_color=MUTED, font=ctk.CTkFont(size=11))
        self.note_label.pack(fill="x", pady=(8, 0))

        self._progress: Optional[goal.GoalProgress] = None
        self._timer = None
        state.on_videos_changed(self.refresh)
        state.on_history_changed(self.refresh)
        self._apply_expanded()
        self.refresh()
        self._schedule_recheck()

    # ---- controls ----

    def _toggle(self) -> None:
        self.settings.expanded = not self.settings.expanded
        self.settings.save()
        self._apply_expanded()

    def _apply_expanded(self) -> None:
        if self.settings.expanded:
            self.details.pack(fill="x", padx=14, pady=(0, 12))
            self.toggle_btn.configure(text="Details ▲")
        else:
            self.details.pack_forget()
            self.toggle_btn.configure(text="Details ▼")

    def _set_years(self, value: str) -> None:
        self.settings.years = int(value.split()[0])
        self.settings.save()
        self.refresh()

    def _set_per_year(self, value: str) -> None:
        self.settings.per_year = int(value)
        self.settings.save()
        self.refresh()

    def _schedule_recheck(self) -> None:
        self._timer = self.after(RECHECK_MS, self._recheck)

    def _recheck(self) -> None:
        self.refresh()
        self._schedule_recheck()

    def destroy(self) -> None:
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except Exception:
                pass
        self.state.off_history_changed(self.refresh)
        super().destroy()

    # ---- numbers ----

    def _upload_times(self, long_ids: set) -> tuple[list, list]:
        """When each successful upload happened, split into (Shorts, full-length videos)."""
        shorts, longs = [], []
        for e in list(UploadActivityLog.shared().entries):
            if e.status not in UPLOADED_STATUSES:
                continue
            try:
                t = dt.datetime.fromisoformat(e.uploaded_at)
            except (TypeError, ValueError):
                continue
            (longs if e.video_id in long_ids else shorts).append(t if t.tzinfo else t.astimezone())
        return shorts, longs

    def refresh(self) -> None:
        if not self.winfo_exists():
            return
        try:
            self._refresh()
        except Exception as e:  # a goal display must never take the Upload page down with it
            diagnostics.report_recovered("Working out the long-range goal", e, page="Upload")
            self.summary_label.configure(text="The goal could not be worked out just now.", text_color=WARN)

    def _refresh(self) -> None:
        now = _now()
        today = now.astimezone().date()
        self.settings = s = GoalSettings.load()  # the 3-Month Plan tab edits the per-year setting too
        self._per_day = PlanSettings.load().per_day
        videos = self.state.repo.videos if self.state.repo else []
        have, have_long = goal.banked(videos, now)
        short_times, long_times = self._upload_times({v.video_id for v in videos if not v.is_short})
        pace = goal.upload_pace(short_times, now)
        p = goal.progress(have, self._per_day, s.years, s.per_year)
        self._progress = p

        self.title_label.configure(text=f"{s.years}-YEAR GOAL")
        self.bar.set(p.fraction)
        percent = p.fraction * 100
        self.percent_label.configure(text=f"{percent:.0f}%" if percent >= 1 or percent == 0 else "<1%")
        headline = f"{p.have:,} of {p.needed:,} Shorts banked. "
        if p.remaining == 0:
            self.summary_label.configure(text=headline + "Goal reached.", text_color=GOOD)
        else:
            self.summary_label.configure(text=headline + f"{p.remaining:,} to go. " + self._pace_sentence(p, pace, today),
                                         text_color="#dddddd")

        buffer_days = goal.BUFFER_DAYS
        lines = [
            f"Next 3 months at {self._per_day} a day:  {p.buffer_filled:,} of {p.buffer_slots:,} videos"
            + ("  ✓" if p.buffer_filled >= p.buffer_slots else f"  (about {int(p.buffer_filled / self._per_day)} of {buffer_days} days)"),
            f"Then {s.per_year} a year out to {s.years} years:  {p.years_covered:,} of {s.years:,} years covered"
            + (f"  (to about {today.year + p.years_covered})" if p.years_covered else ""),
        ]
        long_p = goal.progress(have_long, goal.LONG_PER_DAY, s.years, s.per_year)
        lines.append(f"Full-length videos (Fridays):  {long_p.have:,} of {long_p.needed:,} banked"
                     + ("  -- none scheduled yet" if long_p.have == 0 else ""))
        self.breakdown_label.configure(text="\n".join(lines))

        rows = ["Uploads a day      Time to the goal        Reached around"]
        for rate in range(self._per_day + 1, self._per_day + 5):
            est = goal.estimate(p, rate, self._per_day, today)
            rows.append(f"{rate:<19}{goal.describe_span(est.days) if est.days is not None else 'never':<24}{_date(est.reached_on) if est.days is not None else '-'}")
        self.what_if_label.configure(text="\n".join(rows))
        self._update_rate_result()

        as_of = getattr(self.state.repo, "last_refreshed", None) if self.state.repo else None
        note = (f"{self._per_day} Shorts publish every day while you fill the queue, so only uploads above {self._per_day} a day move the goal forward. "
                "This counts and estimates only; it does not move or upload anything. \"Years covered\" is how far your banked videos "
                "would reach if spread that way -- it does not change the dates they are scheduled for now.")
        if as_of is not None:
            note += f"\nSchedule last read from YouTube: {_date(as_of.astimezone().date())}."
        self.note_label.configure(text=note)

    def _pace_sentence(self, p, pace, today: dt.date) -> str:
        """The estimate at the user's own pace: the last 30 days if they have been uploading, and the pace they had when they were."""
        per_day = self._per_day
        current = goal.estimate(p, pace.last_30_days, per_day, today)
        if current.days is not None:
            return (f"At your pace over the last 30 days ({pace.last_30_days:.1f} a day): {goal.describe_span(current.days)}, "
                    f"around {_date(current.reached_on)}.")
        if pace.total == 0:
            text = "No uploads recorded yet"
        elif pace.last_30_days == 0:
            text = f"No uploads in the last 30 days (last one {_date(pace.last)})"
        else:
            text = f"You are uploading {pace.last_30_days:.1f} a day, not more than the {per_day} that publish"
        if current.runs_out_on is not None:
            text += f", so at this pace the queue runs out around {_date(current.runs_out_on)}"
        text += "."
        usual = goal.estimate(p, pace.active, per_day, today)
        if pace.total and usual.days is not None:
            text += (f" At the {pace.active:.1f} a day you averaged from {_date(pace.first)} to {_date(pace.last)}: "
                     f"{goal.describe_span(usual.days)}.")
        else:
            text += f" Uploading {per_day + 1} a day would get there in {goal.describe_span(goal.estimate(p, per_day + 1, per_day, today).days)}."
        return text

    def _update_rate_result(self) -> None:
        p = self._progress
        text = self.rate_var.get().strip().replace(",", ".")
        if p is None or not text:
            self.rate_result_label.configure(text="")
            return
        try:
            rate = float(text)
        except ValueError:
            rate = -1
        if not 0 <= rate <= 1000:
            self.rate_result_label.configure(text="type a number")
            return
        today = _now().astimezone().date()
        est = goal.estimate(p, rate, self._per_day, today)
        if p.remaining == 0:
            self.rate_result_label.configure(text="already reached")
        elif est.days is not None:
            self.rate_result_label.configure(text=f"{goal.describe_span(est.days)}, around {_date(est.reached_on)}")
        elif est.runs_out_on is not None:
            self.rate_result_label.configure(text=f"never -- the queue would run out around {_date(est.runs_out_on)}")
        else:
            self.rate_result_label.configure(text="never -- that is exactly what publishes each day, so the total stays the same")
