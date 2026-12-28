"""THE 3-MONTH PLAN tab: the next 3 months kept full, everything beyond spread over the years (scheduling/buffer_plan.py).

Nothing is written to YouTube until "Confirm & Apply" is confirmed. After that, uploads go where the plan says, and if the
automatic switch is turned on, the app keeps YouTube up to date by itself while it is open: the 3 months are refilled whenever
it runs, the years beyond are re-spread once a week, and part of each day's YouTube allowance is always left for uploading."""
from __future__ import annotations

import datetime as dt
from tkinter import messagebox
from typing import Optional

import customtkinter as ctk

from data import diagnostics
from data.auto_schedule_config import AutoScheduleConfig
from data.goal_settings import PER_YEAR_CHOICES, GoalSettings
from data.plan_settings import PlanSettings, parse_time
from data.queue_order import LongVideoOrderStore, QueueOrderStore
from scheduling import buffer_plan as bp
from scheduling.engine import ScheduleResult
from ui.app_state import AppState
from ui.schedule_apply import apply_schedule_result
from ui.threading_utils import safe_after, start_worker
from ui.widgets.dev_tag import DevTag
from youtube.quota import COST_VIDEOS_UPDATE

MUTED = "#888888"
GOOD = "#7fd17f"
WARN = "#e0a04a"
TEXT = "#dddddd"
UPLOAD_RESERVE_UNITS = 3200  # an automatic update always leaves room for at least two uploads that day
RELAY_EVERY = dt.timedelta(days=7)
RECHECK_MS = 6 * 60 * 60 * 1000


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _when(t: dt.datetime) -> str:
    local = t.astimezone()
    return f"{local:%a} {local.day:>2} {local:%b %Y %H:%M}"


def _beyond_text(lane: bp.LaneSummary) -> str:
    if not lane.beyond:
        return "."
    years = str(lane.first_year) if lane.first_year == lane.last_year else f"{lane.first_year}-{lane.last_year}"
    if lane.beyond == 1:
        return f", and 1 more is in {years}."
    return f", and {lane.beyond:,} more are spread over {years}."


class PlanPage(ctk.CTkFrame):
    def __init__(self, master, state: AppState, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.state = state
        self.settings = PlanSettings.load()
        self._plan: Optional[bp.Plan] = None
        self._busy = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll.grid(row=0, column=0, sticky="nsew")

        header = ctk.CTkFrame(self.scroll, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 4))
        ctk.CTkLabel(header, text="3-Month Plan", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        DevTag(header, state, "0.18").show(side="left", padx=(8, 0))
        ctk.CTkLabel(
            self.scroll, anchor="w", justify="left", wraplength=1000, text_color=MUTED,
            text="The next 3 months stay full (Shorts every day, full-length videos every Friday). Everything beyond is spread "
                 "over the years, one a year first. The order is always your code order.",
        ).pack(fill="x", padx=16, pady=(0, 10))

        row = ctk.CTkFrame(self.scroll, fg_color="transparent")
        row.pack(fill="x", padx=16)
        ctk.CTkLabel(row, text="Shorts a day").pack(side="left")
        self.per_day_btn = ctk.CTkSegmentedButton(row, values=[str(n) for n in range(1, 7)], command=self._set_per_day)
        self.per_day_btn.set(str(self.settings.per_day))
        self.per_day_btn.pack(side="left", padx=(8, 18))
        ctk.CTkLabel(row, text="Videos a year after the 3 months").pack(side="left")
        self.per_year_btn = ctk.CTkSegmentedButton(row, values=[str(n) for n in PER_YEAR_CHOICES], command=self._set_per_year)
        self.per_year_btn.set(str(GoalSettings.load().per_year))
        self.per_year_btn.pack(side="left", padx=(8, 18))
        ctk.CTkLabel(row, text="Friday time").pack(side="left")
        self.friday_var = ctk.StringVar(value=self.settings.friday)
        self.friday_entry = ctk.CTkEntry(row, textvariable=self.friday_var, width=62)
        self.friday_entry.pack(side="left", padx=(8, 0))
        self.friday_entry.bind("<Return>", lambda _e: self._set_friday())
        self.friday_entry.bind("<FocusOut>", lambda _e: self._set_friday())
        DevTag(row, state, "0.18.1").show(side="left", padx=(8, 0))

        self.summary_label = ctk.CTkLabel(self.scroll, text="", anchor="w", justify="left", wraplength=1000)
        self.summary_label.pack(fill="x", padx=16, pady=(12, 4))
        DevTag(self.scroll, state, "0.18.2").show(anchor="w", padx=16)

        buttons = ctk.CTkFrame(self.scroll, fg_color="transparent")
        buttons.pack(fill="x", padx=16, pady=(4, 4))
        self.check_btn = ctk.CTkButton(buttons, text="Refresh from YouTube", width=170, fg_color="transparent", border_width=1, command=self._check)
        self.check_btn.pack(side="left")
        self.confirm_btn = ctk.CTkButton(buttons, text="Confirm & Apply", width=160, command=self._confirm)
        self.confirm_btn.pack(side="left", padx=(8, 0))
        self.stop_btn = ctk.CTkButton(buttons, text="Stop Using the Plan", width=150, fg_color="transparent", border_width=1, command=self._stop)
        DevTag(buttons, state, "0.18.3").show(side="left", padx=(8, 0))
        self.auto_var = ctk.BooleanVar(value=self.settings.auto)
        self.auto_switch = ctk.CTkSwitch(buttons, text="Keep it up to date automatically", variable=self.auto_var, command=self._set_auto)
        self.auto_switch.pack(side="right")
        DevTag(buttons, state, "0.18.4").show(side="right", padx=(0, 8))

        self.status_label = ctk.CTkLabel(self.scroll, text="", anchor="w", justify="left", wraplength=1000, text_color=MUTED)
        self.status_label.pack(fill="x", padx=16, pady=(2, 6))
        self.preview = ctk.CTkTextbox(self.scroll, height=380, font=ctk.CTkFont(family="Consolas", size=12), wrap="none")
        self.preview.pack(fill="x", padx=16, pady=(0, 20))
        DevTag(self.scroll, state, "0.18.5").show(anchor="w", padx=16)

        self.recompute()
        self.after(RECHECK_MS, self._recheck)

    # ---- the plan ----

    def on_tab_focus(self) -> None:
        if not self._busy:
            self.recompute()

    def _build(self, relay: bool = True) -> bp.Plan:
        settings, goal = PlanSettings.load(), GoalSettings.load()
        videos = list(self.state.repo.videos) if self.state.repo else []
        shorts, longs = QueueOrderStore.shared(reload=True), LongVideoOrderStore()
        if self.state.repo and self.state.repo.refreshed_this_session:
            bp.register_new(videos, shorts, longs)
        now = _now()
        times = AutoScheduleConfig.load().get_slot_times(settings.per_day)
        short_lane, long_lane = bp.make_lanes(times, settings.friday_time, goal.per_year, goal.years, now)
        return bp.build_plan(videos, shorts, longs, short_lane, long_lane, now, relay=relay)

    def recompute(self) -> None:
        self.settings = PlanSettings.load()
        self.per_year_btn.set(str(GoalSettings.load().per_year))  # the Upload page's goal panel edits the same setting
        try:
            self._plan = self._build()
        except Exception as e:
            self._plan = None
            diagnostics.report_recovered("Working out the 3-month plan", e, page="3-Month Plan")
            self.summary_label.configure(text=f"The plan could not be worked out ({type(e).__name__}: {e}).", text_color=WARN)
        else:
            self._render()
        self._update_buttons()

    def _render(self) -> None:
        plan = self._plan
        shorts, longs = plan.lanes[bp.SHORT], plan.lanes[bp.LONG]
        lines = [f"Shorts: {shorts.in_buffer:,} of {shorts.capacity:,} places in the next 3 months are filled"
                 + _beyond_text(shorts),
                 f"Full-length videos: {longs.in_buffer:,} of {longs.capacity:,} Fridays in the next 3 months are filled"
                 + _beyond_text(longs)]
        n = len(plan.changed_rows)
        if plan.errors:
            lines += plan.errors
        elif n:
            budget = max(1, self.state.config.daily_quota_budget_units)
            units = n * COST_VIDEOS_UPDATE
            lines.append(f"{n:,} video(s) would get a new date on YouTube (about {units:,} of the day's {budget:,} units"
                         + (f", so about {-(-units // budget)} days" if units > budget else "") + ").")
        else:
            lines.append("YouTube already matches the plan.")
        if self.settings.active:
            lines.append("The plan is ON: new uploads go where it puts them.")
        self.summary_label.configure(text="\n".join(lines), text_color=WARN if plan.errors else TEXT)

        out = []
        for kind, title in ((bp.SHORT, "SHORTS"), (bp.LONG, "FULL-LENGTH VIDEOS")):
            rows = [r for r in plan.rows if r.kind == kind]
            for inside, heading in ((True, "next 3 months"), (False, "beyond")):
                part = [r for r in rows if r.in_buffer is inside]
                if not part:
                    continue
                out.append(f"{title} - {heading}")
                for r in part:
                    was = f"(was {_when(r.old)})" if r.changed else ""
                    out.append(f"  {r.code:<10}{_when(r.new)}  {was:<30}{r.title[:60]}")
                out.append("")
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", "\n".join(out) if out else "Nothing is scheduled.")
        self.preview.configure(state="disabled")

    def _update_buttons(self) -> None:
        plan, active = self._plan, self.settings.active
        changes = len(plan.changed_rows) if plan else 0
        ready = bool(plan and plan.ok and not self._busy and (changes or not active))
        self.confirm_btn.configure(state="normal" if ready else "disabled", text="Confirm & Apply" if changes or active else "Use This Plan")
        self.check_btn.configure(state="disabled" if self._busy else "normal")
        if active:
            self.stop_btn.pack(side="left", padx=(8, 0), after=self.confirm_btn)
        else:
            self.stop_btn.pack_forget()
        self.auto_var.set(self.settings.auto)
        self.auto_switch.configure(state="normal" if active else "disabled")

    # ---- settings ----

    def _save(self, **changes) -> None:
        self.settings = PlanSettings.load()
        for key, value in changes.items():
            setattr(self.settings, key, value)
        try:
            self.settings.save()
        except OSError as e:
            diagnostics.report_recovered("Saving the plan settings", e, page="3-Month Plan")
            self.status_label.configure(text=f"The setting could not be saved: {e}", text_color=WARN)

    def _set_per_day(self, value: str) -> None:
        self._save(per_day=int(value))
        self.recompute()
        self.state.notify_videos_changed()  # the goal panel counts with the same daily rate

    def _set_per_year(self, value: str) -> None:
        goal = GoalSettings.load()
        goal.per_year = int(value)
        goal.save()
        self.recompute()
        self.state.notify_videos_changed()

    def _set_friday(self) -> None:
        text = self.friday_var.get().strip()
        t = parse_time(text)
        if t is None:
            self.friday_var.set(self.settings.friday)
            self.status_label.configure(text="The Friday time has to look like 10:00.", text_color=WARN)
        elif f"{t:%H:%M}" != self.settings.friday:
            self._save(friday=f"{t:%H:%M}")
            self.recompute()

    def _set_auto(self) -> None:
        self._save(auto=bool(self.auto_var.get()))
        self.status_label.configure(
            text="The app will now keep YouTube up to date by itself while it is open (starting the next time it opens or refreshes)."
            if self.settings.auto else "Automatic updates are off.", text_color=MUTED)

    def _stop(self) -> None:
        self._save(active=False, auto=False)
        self.status_label.configure(text="The plan is off. Videos keep the dates they have; new uploads follow the Upload page again.", text_color=MUTED)
        self.recompute()

    # ---- refresh / apply ----

    def _refresh_then(self, then, name: str) -> None:
        """Reads the schedule from YouTube in the background, then calls then(error or None) on the main thread."""
        self._busy = True
        self._update_buttons()
        self.status_label.configure(text="Reading your schedule from YouTube...", text_color=MUTED)

        def worker():
            err = None
            try:
                self.state.repo.refresh()
            except Exception as e:
                err = (f"Could not read your schedule from YouTube ({type(e).__name__}: {str(e)[:120]}). Nothing was changed. "
                       "If it says invalid_grant, sign in again on the Settings tab.")
            safe_after(self, lambda: then(err))

        start_worker(worker, name=name, page="3-Month Plan",
                     on_error=lambda e: safe_after(self, lambda: then(f"Could not read your schedule: {e}. Nothing was changed.")))

    def _check(self) -> None:
        if self._busy or not self.state.repo:
            return

        def then(err):
            self._busy = False
            self.status_label.configure(text=err or "Read from YouTube just now.", text_color=WARN if err else GOOD)
            self.recompute()

        self._refresh_then(then, "3-month plan refresh")

    def _confirm(self) -> None:
        plan = self._plan
        if self._busy or plan is None or not plan.ok or not self.state.repo:
            return
        if self.state.upload_busy:
            self.status_label.configure(text="An upload is running. Try again when it has finished.", text_color=WARN)
            return
        n = len(plan.changed_rows)
        if n and not messagebox.askyesno(
            "Apply the 3-month plan?",
            f"{n} video(s) get a new date or time on YouTube. Their order does not change.\n\n"
            f"Videos beyond the next 3 months are given dates in later years.\n"
            f"About {n * COST_VIDEOS_UPDATE:,} YouTube API units (uploads use the same daily allowance).\n\n"
            "Every change is recorded in the schedule-change history.\n\nApply it?",
        ):
            return
        confirmed = plan.signature()
        self._refresh_then(lambda err: self._start_apply(confirmed, err), "3-month plan pre-apply refresh")

    def _start_apply(self, confirmed: tuple, err: Optional[str]) -> None:
        if not self.winfo_exists():
            return
        fresh = None if err else self._build()
        if fresh is None or not fresh.ok or fresh.signature() != confirmed:
            self._busy = False
            self.status_label.configure(
                text=err or "Your schedule changed since the preview, so nothing was sent. Check the new preview and confirm again.",
                text_color=WARN)
            self.recompute()
            return
        if not fresh.changed_rows:
            self._busy = False
            self._save(active=True, last_relay=_now().isoformat())
            self.status_label.configure(text="The plan is on.", text_color=GOOD)
            self.recompute()
            return
        self._send(fresh, fresh.to_result(), relay=True, complete=True)

    def _send(self, plan: bp.Plan, result: ScheduleResult, relay: bool, complete: bool) -> None:
        self._busy = True
        self._update_buttons()

        def status_cb(text: str) -> None:
            safe_after(self, lambda: self.status_label.configure(text=text, text_color=MUTED))

        def done_cb(succeeded: int, total: int, failed: list) -> None:
            safe_after(self, lambda: self._done(succeeded, total, failed, relay, complete))

        def order_check() -> list:
            again = self._build(relay=relay)
            if not again.ok:
                return again.errors
            if [r.video_id for r in again.rows] != [r.video_id for r in plan.rows]:
                return ["The queue changed since the plan was worked out."]
            return []

        error = apply_schedule_result(self.state, result, f"3-Month Plan ({len(result.assignments)} video(s) rescheduled)",
                                      status_cb, done_cb, order_check=order_check, require_scheduled=True)
        if error:
            self._busy = False
            self.status_label.configure(text=error, text_color=WARN)
            self.recompute()

    def _done(self, succeeded: int, total: int, failed: list, relay: bool, complete: bool) -> None:
        self._busy = False
        if succeeded:
            changes = {"active": True}
            if relay and complete and not failed:
                changes["last_relay"] = _now().isoformat()
            self._save(**changes)
        self.state.notify_videos_changed()
        self.state.notify_history_changed()
        self.recompute()
        if failed:
            self.status_label.configure(
                text=f"Moved {succeeded} of {total}. {len(failed)} problem(s):\n" + "\n".join(failed[-4:])
                     + "\nRun it again later; only the videos that still differ are changed.", text_color=WARN)
        else:
            self.status_label.configure(text=f"Done: {succeeded} video(s) moved on YouTube.", text_color=GOOD)

    # ---- automatic ----

    def auto_run(self) -> None:
        """Brings YouTube up to date without asking -- only if you turned the switch on, the schedule was just read from
        YouTube, and no upload is running."""
        settings = PlanSettings.load()
        if not (settings.active and settings.auto) or self._busy or self.state.upload_busy:
            return
        if not self.state.repo or not self.state.repo.refreshed_this_session or not self.state.client:
            return
        try:
            last = dt.datetime.fromisoformat(settings.last_relay) if settings.last_relay else None
            relay = last is None or _now() - last >= RELAY_EVERY
            plan = self._build(relay=relay)
            if not plan.ok:
                self.status_label.configure(text=f"Automatic update paused: {plan.errors[0]}", text_color=WARN)
                return
            if not plan.changed_rows:
                if relay:
                    self._save(last_relay=_now().isoformat())
                return
            allowance = self.state.client.quota.remaining(self.state.config.daily_quota_budget_units)
            room = (allowance - UPLOAD_RESERVE_UNITS) // COST_VIDEOS_UPDATE
            if room <= 0:
                self.status_label.configure(text="Automatic update waits for tomorrow: the rest of today's allowance is kept for uploads.", text_color=MUTED)
                return
            moves = plan.to_result().assignments
            self._send(plan, ScheduleResult(assignments=moves[:room]), relay=relay, complete=room >= len(moves))
        except Exception as e:
            diagnostics.report_recovered("Updating the 3-month plan automatically", e, page="3-Month Plan")

    def _recheck(self) -> None:
        self.after(RECHECK_MS, self._recheck)
        settings = PlanSettings.load()
        if not (settings.active and settings.auto) or self._busy or self.state.upload_busy or not self.state.repo:
            return

        def then(err):
            self._busy = False
            self.recompute()
            if err:
                self.status_label.configure(text=err, text_color=WARN)
            else:
                self.auto_run()

        self._refresh_then(then, "3-month plan automatic refresh")
