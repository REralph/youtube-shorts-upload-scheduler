"""THE LONG-RANGE GOAL: the counting and estimating (scheduling/goal.py) and the panel on the Upload page."""
import sys, os, json, tempfile, pathlib, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
TMP = pathlib.Path(tempfile.mkdtemp())
import data.queue_order as qo, data.upload_activity as ua, data.goal_settings as gs, data.config as m_config
import data.error_log as m_el, data.crash_log as m_cl, data.history as m_hist
qo.QUEUE_ORDER_PATH = TMP / "queue.json"; ua.UPLOAD_ACTIVITY_PATH = TMP / "ua.json"; gs.GOAL_SETTINGS_PATH = TMP / "goal.json"
m_config.CONFIG_PATH = TMP / "config.json"; m_el.ERROR_LOG_PATH = TMP / "el.json"; m_cl.CRASH_LOG_PATH = TMP / "cl.json"; m_hist.HISTORY_PATH = TMP / "h.json"

from data.goal_settings import GoalSettings
from data.upload_activity import STATUS_FAILED, STATUS_VERIFIED, UploadActivityEntry, UploadActivityLog
from scheduling import goal
from youtube.models import Video

errors = []
def check(name, actual, expected=True):
    ok = actual == expected
    print(("PASS" if ok else "FAIL"), name, "->" if not ok else "", (actual, expected) if not ok else "")
    if not ok: errors.append(name)

TODAY = dt.date(2027, 1, 1)
NOW = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.timezone.utc)

print("\n--- what the goal is ---")
p = goal.progress(189, 2)
check("3 months at 2 a day is 182 videos; plus one a year for 200 years = 382", (p.buffer_slots, p.needed), (182, 382))
check("189 banked: buffer full, 7 years covered, 193 to go", (p.buffer_filled, p.years_covered, p.remaining), (182, 7, 193))
check("the bar is the share of the videos needed", round(p.fraction, 3), round(189 / 382, 3))
check("two a year doubles the long-range part", (goal.progress(189, 2, per_year=2).needed, goal.progress(189, 2, per_year=2).years_covered), (582, 3))
check("full-length videos, one a week: 13 Fridays plus 200", goal.progress(0, 1 / 7).needed, 213)
check("a short buffer counts only what is there", (goal.progress(50, 2).buffer_filled, goal.progress(50, 2).years_covered), (50, 0))
check("beyond the goal is 100%, nothing left, never more than the target years", (goal.progress(9999, 2).fraction, goal.progress(9999, 2).remaining, goal.progress(9999, 2).years_covered), (1.0, 0, 200))

print("\n--- how long it takes ---")
e = goal.estimate(p, 5, 2, TODAY)
check("only uploads ABOVE the publishing rate count: 193 to go at 5 a day with 2 publishing = 65 days", (e.days, e.reached_on), (65, TODAY + dt.timedelta(days=65)))
e = goal.estimate(p, 0, 2, TODAY)
check("no uploads: never, and the queue runs out in 94 days", (e.days, e.runs_out_on), (None, TODAY + dt.timedelta(days=94)))
e = goal.estimate(p, 2, 2, TODAY)
check("exactly the publishing rate: never, and it does not run out either", (e.days, e.runs_out_on), (None, None))
check("already reached: 0 days", goal.estimate(goal.progress(400, 2), 0, 2, TODAY).days, 0)
far = goal.estimate(p, 2.000001, 2, TODAY)
check("a pace barely above the publishing rate gives a number, not a crash (even past any calendar)", (far.days > 1_000_000, far.reached_on), (True, None))
check("spans read naturally", [goal.describe_span(d) for d in (1, 10, 40, 75, 365, 500, 4000)],
      ["1 day", "10 days", "about 6 weeks", "about 2 months", "about 1 year", "about 1 year 4 months", "about 10 years"])

print("\n--- how fast you upload ---")
times = [NOW - dt.timedelta(days=60) + dt.timedelta(days=i // 5) for i in range(150)]   # 5 a day for 30 days, a month ago
pace = goal.upload_pace(times, NOW)
check("5 a day while active, nothing in the last 30 days", (pace.total, round(pace.active, 2), pace.last_30_days), (150, 5.0, 0.0))
check("no uploads at all", goal.upload_pace([], NOW), goal.UploadPace(0, 0.0, 0.0, None, None))
check("90 uploads in the last 30 days = 3 a day", goal.upload_pace([NOW - dt.timedelta(days=i % 30, hours=1) for i in range(90)], NOW).last_30_days, 3.0)

print("\n--- what counts as banked ---")
def vid(i, days, secs=20, privacy="private"):
    return Video(video_id=f"V{i}", title=f"t{i}", description="", thumbnail_url="", duration_seconds=secs, privacy_status=privacy,
                 publish_at=NOW + dt.timedelta(days=days) if days is not None else None)
check("scheduled and not yet published: Shorts and full-length counted apart; past, public and unscheduled ignored",
      goal.banked([vid(1, 1), vid(2, 30), vid(3, -1), vid(4, 2, privacy="public"), vid(5, None), vid(6, 7, secs=700)], NOW), (2, 1))

print("\n--- the settings ---")
check("defaults: 200 years, 1 a year, details closed", (GoalSettings.load().years, GoalSettings.load().per_year, GoalSettings.load().expanded), (200, 1, False))
gs.GOAL_SETTINGS_PATH.write_text(json.dumps({"years": 7, "per_year": "lots", "expanded": "yes"}))
check("nonsense in the file falls back to the defaults", (GoalSettings.load().years, GoalSettings.load().per_year, GoalSettings.load().expanded), (200, 1, False))
GoalSettings(years=100, per_year=2, expanded=True).save()
check("saved and read back", (GoalSettings.load().years, GoalSettings.load().per_year, GoalSettings.load().expanded), (100, 2, True))
gs.GOAL_SETTINGS_PATH.unlink()

print("\n--- the panel ---")
import customtkinter as ctk
from data.config import AppConfig
from ui.app_state import AppState
from ui.widgets import goal_panel as gp
gp._now = lambda: NOW
root = ctk.CTk(); root.geometry("1100x700")
cb_errors = []
root.report_callback_exception = lambda e, v, t: cb_errors.append((e.__name__, str(v)))
def pump(s=0.3): root.after(int(s * 1000), root.quit); root.mainloop()

class Repo:
    last_refreshed = NOW - dt.timedelta(days=7)
    def __init__(self, videos): self.videos = videos
def entry(i, when, status=STATUS_VERIFIED):
    return UploadActivityEntry(filename=f"q{i}.mov", uploaded_at=when.isoformat(), status=status, video_id=f"V{i}")
UploadActivityLog._shared = None
log = UploadActivityLog.shared(); log.entries[:] = [entry(i, t) for i, t in enumerate(times)] + [entry(999, NOW, STATUS_FAILED)]
state = AppState(AppConfig()); state.repo = Repo([vid(i, i // 2 + 1) for i in range(189)])
panel = gp.GoalPanel(root, state); panel.pack(fill="x"); pump()
check("title, bar and percentage", (panel.title_label.cget("text"), round(panel.bar.get(), 3), panel.percent_label.cget("text")), ("200-YEAR GOAL", round(189 / 382, 3), "49%"))
s = panel.summary_label.cget("text")
check("the line says how many, how far, that nothing was uploaded lately and when the queue runs out",
      all(x in s for x in ("189 of 382 Shorts banked", "193 to go", "No uploads in the last 30 days", "runs out")), True)
check("...and what the pace you had would mean (5 a day = 193 more at 3 net = 65 days)", "5.0 a day" in s and "about 9 weeks" in s, True)
check("a failed upload is not counted in the pace", "5.0 a day" in s, True)
check("details start closed", (panel.details.winfo_manager(), panel.toggle_btn.cget("text")), ("", "Details ▼"))
panel.toggle_btn.invoke(); pump()
check("opening them shows the breakdown", ("182 of 182 videos  ✓" in panel.breakdown_label.cget("text"), "7 of 200 years covered" in panel.breakdown_label.cget("text"),
      "Full-length videos (Fridays):  0 of 213" in panel.breakdown_label.cget("text"), panel.details.winfo_manager()), (True, True, True, "pack"))
check("...the table of daily rates", [line.split()[0] for line in panel.what_if_label.cget("text").splitlines()[1:]], ["3", "4", "5", "6"])
check("...and the choice to open them is remembered", GoalSettings.load().expanded, True)
panel.rate_var.set("5"); pump(0.1)
check("typing a rate answers for that rate", panel.rate_result_label.cget("text").startswith("about 9 weeks, around"), True)
panel.rate_var.set("1"); pump(0.1)
check("a rate under the publishing rate says never and when it runs out", panel.rate_result_label.cget("text").startswith("never -- the queue would run out"), True)
panel.rate_var.set("2"); pump(0.1)
check("exactly the publishing rate", "stays the same" in panel.rate_result_label.cget("text"), True)
panel.rate_var.set("abc"); pump(0.1)
check("nonsense asks for a number", panel.rate_result_label.cget("text"), "type a number")
panel._set_per_year("2"); pump(0.1)
check("2 a year raises the target to 582", "189 of 582" in panel.summary_label.cget("text"), True)
panel._set_years("50 years"); pump(0.1)
check("a 50-year target: 282, and the title follows", (panel.title_label.cget("text"), "189 of 282" in panel.summary_label.cget("text")), ("50-YEAR GOAL", True))
panel._set_years("200 years"); panel._set_per_year("1")

state.repo.videos = [vid(i, i // 2 + 1) for i in range(400)]; state.notify_videos_changed(); pump()
check("the panel follows the schedule: past the goal it says so", ("Goal reached" in panel.summary_label.cget("text"), panel.percent_label.cget("text"), panel.bar.get()), (True, "100%", 1.0))
log.entries[:] = [entry(i, NOW - dt.timedelta(days=i % 30, hours=1)) for i in range(150)]
state.repo.videos = [vid(i, i // 2 + 1) for i in range(189)]; state.notify_history_changed(); state.notify_videos_changed(); pump()
check("when you ARE uploading it estimates from the last 30 days (5 a day)", "At your pace over the last 30 days (5.0 a day): about 9 weeks" in panel.summary_label.cget("text"), True)
log.entries[:] = []; state.repo.videos = []; state.notify_videos_changed(); pump()
check("an empty channel does not break it", ("0 of 382" in panel.summary_label.cget("text"), "No uploads recorded yet" in panel.summary_label.cget("text"), panel.percent_label.cget("text")), (True, True, "0%"))
panel.destroy(); pump(0.2)
state.notify_videos_changed(); state.notify_history_changed(); pump(0.2)
check("after it is gone, later updates are ignored without errors", cb_errors, [])

if errors:
    print("\nFAILURES:", errors); os._exit(1)
print("\nALL CHECKS PASSED"); os._exit(0)
