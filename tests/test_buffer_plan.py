"""THE 3-MONTH PLAN: the calculation, the full-length ledger, the tab, applying to a fake YouTube, the automatic switch, and where
the Upload page puts new videos."""
import sys, os, json, time, tempfile, pathlib, dataclasses, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

TMP = pathlib.Path(tempfile.mkdtemp())
import data.config as m_config, data.auto_schedule_config as asc, data.upload_activity as ua, data.history as m_hist, data.goal_settings as gs
import data.error_log as m_el, data.crash_log as m_cl, data.shorts_folder as m_sf, data.session_state as m_ss, data.queue_order as qo
import youtube.quota as m_quota
asc.AUTO_SCHEDULE_CONFIG_PATH = TMP / "asc.json"; m_config.CONFIG_PATH = TMP / "config.json"; ua.UPLOAD_ACTIVITY_PATH = TMP / "ua.json"
m_el.ERROR_LOG_PATH = TMP / "el.json"; m_cl.CRASH_LOG_PATH = TMP / "cl.json"; m_sf.REGISTRY_PATH = TMP / "sf.json"; m_ss.SESSION_PATH = TMP / "ss.json"
m_hist.HISTORY_PATH = TMP / "hist.json"; qo.QUEUE_ORDER_PATH = TMP / "queue_order.json"; gs.GOAL_SETTINGS_PATH = TMP / "goal.json"
m_quota.QUOTA_PATH = TMP / "quota.json"
asc.AUTO_SCHEDULE_CONFIG_PATH.write_text(json.dumps({"slot_presets": {"2": ["06:00", "08:00"], "3": ["06:00", "09:00", "10:00"]}}), encoding="utf-8")

import customtkinter as ctk
from tkinterdnd2 import TkinterDnD
import tkinter.messagebox as tk_messagebox
from data.goal_settings import GoalSettings
from data.plan_settings import PlanSettings, settings_path
from data.queue_order import LongVideoOrderStore, QueueOrderStore
from scheduling import buffer_plan as bp
from ui.app_state import AppState
from ui.pages import plan_page as page_mod
from youtube.client import VideoNotModifiableError
from youtube.models import Video

errors = []
def check(name, actual, expected=True):
    ok = actual == expected
    print(("PASS" if ok else "FAIL"), name, "->" if not ok else "", (actual, expected) if not ok else "")
    if not ok: errors.append(name)

dialogs = []; answer = [True]
tk_messagebox.askyesno = lambda *a, **k: (dialogs.append(a) or answer[0])

NOW = dt.datetime(2030, 1, 2, 0, 0).astimezone()      # a Wednesday; the 3 months run to 3 April 2030
page_mod._now = lambda: NOW
TODAY = NOW.date()
def day(n): return TODAY + dt.timedelta(days=n)
def at(d, hh, mm=0): return dt.datetime.combine(d, dt.time(hh, mm)).astimezone()
def vid(n, sched, secs=30, privacy="private"):
    return Video(video_id=f"V{n:04d}", title=f"Video {n}", description="", thumbnail_url="", duration_seconds=secs, privacy_status=privacy,
                 publish_at=sched, published_at=at(dt.date(2029, 1, 1), 12) + dt.timedelta(minutes=n))

_count = [0]
def fresh_ledger(videos=()):
    """A new, empty pair of ledgers (and plan settings) with the Shorts in `videos` recorded in the order given."""
    _count[0] += 1
    folder = TMP / f"ledger{_count[0]}"; folder.mkdir()
    qo.QUEUE_ORDER_PATH = folder / "queue_order.json"; QueueOrderStore.reset_shared()
    store = QueueOrderStore.shared()
    store.adopt([(v.video_id, v.title, "test", "") for v in videos if v.is_short])
    return store

def lanes(per_year=1, years=200, times=(dt.time(6), dt.time(8)), friday=dt.time(10), now=NOW):
    return bp.make_lanes(times, friday, per_year, years, now)
def plan_of(videos, store, now=NOW, relay=True, **kw):
    longs = LongVideoOrderStore()
    bp.register_new(videos, store, longs)
    s, l = lanes(now=now, **kw)
    return bp.build_plan(videos, store, longs, s, l, now, relay=relay)
def applied(videos, plan):
    new = {r.video_id: r.new for r in plan.rows}
    return [dataclasses.replace(v, publish_at=new.get(v.video_id, v.publish_at)) for v in videos]

print("\n--- the 3 months, then the years ---")
# 189 Shorts, piled up unevenly (5 a day), as a messy schedule would be
many = [vid(i, at(day(1 + i // 5), 6 + i % 5)) for i in range(189)]
store = fresh_ledger(many)
p = plan_of(many, store)
s = p.lanes[bp.SHORT]
check("the plan is sound", (p.ok, p.errors), (True, []))
check("182 places (91 days x 2) plus today's two are in the 3 months", (s.capacity, s.in_buffer, s.beyond), (184, 184, 5))
check("the rest go out one a year, starting the first year after the 3 months", [r.new.date() for r in p.rows if not r.in_buffer],
      [dt.date(y, 1, 1) for y in range(2031, 2036)])
check("exactly two a day inside the 3 months, at the saved times", [(r.new.date() - TODAY).days for r in p.rows[:4]] + [r.new.hour for r in p.rows[:4]], [0, 0, 1, 1, 6, 8, 6, 8])
check("the order is the code order, beyond the 3 months too", [r.code for r in p.rows], [f"{i:04d}" for i in range(1, 190)])
check("...and the dates only ever go forward", all(a.new < b.new for a, b in zip(p.rows, p.rows[1:])), True)
first = [a.video_id for a in p.to_result().assignments][:3]
check("what matters soonest is written first", first, ["V0000", "V0001", "V0002"])
after = applied(many, p)
check("once applied, nothing more needs changing", len(plan_of(after, store).changed_rows), 0)
check("...and a minute later still nothing", len(plan_of(after, store, now=NOW + dt.timedelta(minutes=30)).changed_rows), 0)

print("\n--- as the days pass it tops itself up ---")
later = NOW + dt.timedelta(days=2)
p2 = plan_of(after, store, now=later, relay=False)
s2 = p2.lanes[bp.SHORT]
check("two days later the next 4 videos in line are pulled into the 3 months", (s2.beyond, [r.code for r in p2.changed_rows]), (1, ["0185", "0186", "0187", "0188"]))
check("...the one still beyond keeps its date without a re-spread", p2.rows[-1].new.date(), dt.date(2035, 1, 1))
p3 = plan_of(after, store, now=later, relay=True)
check("...and a re-spread brings it back to the first free year", p3.rows[-1].new.date(), dt.date(2031, 1, 1))
check("order still holds either way", [all(a.new < b.new for a, b in zip(q.rows, q.rows[1:])) for q in (p2, p3)], [True, True])

print("\n--- one a year first, then two ---")
store = fresh_ledger(many)
q = plan_of(many, store, years=3)   # only 2031-2033 are left to the target: 5 videos need two a year
check("more videos than years -> two a year, earliest years first", [r.new.date() for r in q.rows if not r.in_buffer],
      [dt.date(2031, 1, 1), dt.date(2031, 7, 2), dt.date(2032, 1, 1), dt.date(2032, 7, 1), dt.date(2033, 1, 1)])
q = plan_of(many, store, per_year=2)
check("...or choose two a year yourself", [r.new.year for r in q.rows if not r.in_buffer], [2031, 2031, 2032, 2032, 2033])
huge = [vid(i, at(day(1 + i // 5), 6 + i % 5)) for i in range(500)]
store = fresh_ledger(huge)
q = plan_of(huge, store)
counts = {}
for r in q.rows:
    if not r.in_buffer:
        counts[r.new.year] = counts.get(r.new.year, 0) + 1
check("316 videos over 200 years: EVERY year has one, and the earliest 116 have two", (q.ok, sorted(counts) == list(range(2031, 2231)), sum(1 for n in counts.values() if n == 2), counts[2031], counts[2230]), (True, True, 116, 2, 1))
check("...still in code order", all(a.new < b.new for a, b in zip(q.rows, q.rows[1:])), True)

print("\n--- full-length videos go out on Fridays with their own codes ---")
longs_in = [vid(900 + i, at(day(2 + i), 13), secs=900) for i in range(16)]
shorts_in = [vid(i, at(day(1 + i), 6)) for i in range(4)]
store = fresh_ledger(shorts_in)
q = plan_of(shorts_in + longs_in, store)
fr = [r for r in q.rows if r.kind == bp.LONG]
check("13 Fridays in the 3 months, the other 3 in later years", (q.lanes[bp.LONG].capacity, q.lanes[bp.LONG].in_buffer, q.lanes[bp.LONG].beyond), (13, 13, 3))
check("every one of them is a Friday, at the Friday time inside the 3 months", (all(r.new.weekday() == 4 for r in fr), {r.new.hour for r in fr if r.in_buffer}), (True, {10}))
check("codes V0001... in upload order, separate from the Shorts codes", ([r.code for r in fr][:3], [r.code for r in q.rows if r.kind == bp.SHORT][:2]), (["V0001", "V0002", "V0003"], ["0001", "0002"]))
check("the full-length ledger is its own file beside the Shorts one", LongVideoOrderStore().path, qo.QUEUE_ORDER_PATH.with_name("queue_order_long.json"))

print("\n--- when it cannot be sure, it says so ---")
store = fresh_ledger(shorts_in[:3])
older = dataclasses.replace(shorts_in[3], published_at=at(dt.date(2020, 1, 1), 12))
q = plan_of(shorts_in[:3] + [older], store)
check("an older video with no place in the order stops the plan", (q.ok, "no place in the queue order" in q.errors[0]), (False, True))
_count[0] += 1; qo.QUEUE_ORDER_PATH = TMP / "none.json"; QueueOrderStore.reset_shared()
check("so does having no recorded order at all", plan_of(shorts_in, QueueOrderStore.shared()).ok, False)

print("\n--- where a new upload goes ---")
short_lane, long_lane = lanes()
few = [vid(1, at(day(1), 6)), vid(2, at(day(1), 8))]
check("room in the 3 months: the next place after everything", bp.next_upload_slot(few, short_lane, NOW), (at(day(2), 6), True))
check("nothing scheduled: the first place from today", bp.next_upload_slot([], short_lane, NOW), (at(TODAY, 6), True))
check("3 months full: the next free year", bp.next_upload_slot(after, short_lane, NOW), (at(dt.date(2036, 1, 1), 6), False))
check("a full-length video takes a Friday", bp.next_upload_slot(few, long_lane, NOW), (at(dt.date(2030, 1, 4), 10), True))

print("\n--- settings ---")
fresh_ledger()
s = PlanSettings.load()
check("everything is off until you turn it on", (s.active, s.auto, s.per_day, s.friday), (False, False, 2, "10:00"))
check("they live beside the ledger (so tests never touch the real ones)", settings_path(), qo.QUEUE_ORDER_PATH.with_name("plan_settings.json"))
settings_path().write_text(json.dumps({"active": "yes", "per_day": 40, "friday": "late"}))
s = PlanSettings.load()
check("nonsense falls back to off and the defaults", (s.active, s.per_day, s.friday), (False, 2, "10:00"))
settings_path().unlink()

# =================================================================== the tab, against a fake YouTube
class FakeQuota:
    units_left = 9000
    def remaining(self, budget): return self.units_left
class FakeYouTube:
    def __init__(self, videos):
        self.store = {v.video_id: dataclasses.replace(v, raw_status={"privacyStatus": v.privacy_status}) for v in videos}
        self.writes = []; self.fail = {}; self.quota = FakeQuota()
    def get_videos(self, ids): return [dataclasses.replace(self.store[i]) for i in ids if i in self.store]
    def update_publish_time_with_status(self, vid_, raw, t):
        if vid_ in self.fail: raise VideoNotModifiableError(vid_, self.fail[vid_], "refused")
        self.writes.append((vid_, t)); self.store[vid_] = dataclasses.replace(self.store[vid_], publish_at=t)
class FakeRepo:
    def __init__(self, yt):
        self.yt = yt; self.refreshed_this_session = True; self.last_refreshed = NOW; self._v = {}; self.fail_refresh = None
        self._pull()
    def _pull(self): self._v = {k: dataclasses.replace(v) for k, v in self.yt.store.items() if v.is_scheduled}
    @property
    def videos(self): return sorted(self._v.values(), key=lambda v: v.publish_at)
    def refresh(self, deep=False):
        if self.fail_refresh: raise RuntimeError(self.fail_refresh)
        self._pull()
    def refresh_ids(self, ids): self._pull()

class Root(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self):
        super().__init__(); self.TkdndVersion = TkinterDnD._require(self); self.cb_errors = []
    def report_callback_exception(self, exc, val, tb): self.cb_errors.append((exc.__name__, str(val)))
root = Root(); root.geometry("1200x900")
def pump(s=0.2):
    root.after(int(s * 1000), root.quit); root.mainloop()
def wait_for(cond, timeout=15.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond(): return True
        pump(0.1)
    return cond()

def new_page(videos):
    fresh_ledger(videos)
    m_hist.HISTORY_PATH = TMP / f"hist_{time.time_ns()}.json"
    yt = FakeYouTube(videos)
    st = AppState(m_config.AppConfig()); st.client = yt; st.repo = FakeRepo(yt)
    pg = page_mod.PlanPage(root, st); pg.pack(fill="both", expand=True); pump()
    return pg, st, yt

print("\n--- the tab: preview first ---")
pg, st, yt = new_page(many)
text = pg.summary_label.cget("text")
check("it says what is filled and what goes beyond", ("184 of 184 places" in text, "5 more are spread over 2031-2035" in text), (True, True))
check("...how many dates would change on YouTube", "would get a new date on YouTube" in text, True)
body = pg.preview.get("1.0", "end")
check("the preview lists every video with its code, new date and old one", ("SHORTS - next 3 months" in body, "SHORTS - beyond" in body, "0189" in body, "(was " in body), (True, True, True, True))
check("nothing has been written by looking", (yt.writes, PlanSettings.load().active), ([], False))
check("the automatic switch cannot be used before the plan is on", pg.auto_switch.cget("state"), "disabled")
answer[0] = False; pg.confirm_btn.invoke(); pump(0.4)
check("saying No writes nothing", (yt.writes, len(dialogs)), ([], 1))

print("\n--- confirm and apply ---")
answer[0] = True; pg.confirm_btn.invoke()
check("saying Yes applies it", wait_for(lambda: not pg._busy and PlanSettings.load().active), True)
pump(0.3)
want = {r.video_id: r.new for r in bp.build_plan(st.repo.videos, QueueOrderStore.shared(), LongVideoOrderStore(), *lanes(), NOW).rows}
check("YouTube now holds exactly the plan", all(yt.store[k].publish_at == t for k, t in want.items()) and len(yt.writes) > 100, True)
check("...in code order", [v.video_id for v in st.repo.videos], [v.video_id for v in many])
check("the page says so and is on", ("Done:" in pg.status_label.cget("text"), "YouTube already matches the plan" in pg.summary_label.cget("text"), "The plan is ON" in pg.summary_label.cget("text")), (True, True, True))
check("the history records it", st.history.entries()[0].description.startswith("3-Month Plan") if callable(getattr(st.history, "entries", None)) else st.history._entries[-1].description.startswith("3-Month Plan") or st.history._entries[0].description.startswith("3-Month Plan"), True)

print("\n--- the automatic switch ---")
page_mod._now = lambda: NOW + dt.timedelta(days=2)
n = len(yt.writes)
pg.auto_run(); pump(0.5)
check("switched off: it does nothing by itself", len(yt.writes), n)
pg.auto_var.set(True); pg._set_auto()
st.upload_busy = True; pg.auto_run(); pump(0.4)
check("it waits while an upload is running", len(yt.writes), n)
st.upload_busy = False
yt.quota.units_left = 3250; pg.auto_run()
check("it keeps the allowance uploads need: room for one update only", wait_for(lambda: not pg._busy and len(yt.writes) == n + 1), True)
yt.quota.units_left = 3000; pg.auto_run(); pump(0.4)
check("...and none at all once only the reserve is left", (len(yt.writes), "kept for uploads" in pg.status_label.cget("text")), (n + 1, True))
yt.quota.units_left = 9000; pg.auto_run()
check("with room it pulls the next videos forward by itself (no question asked)", wait_for(lambda: not pg._busy and len(yt.writes) == n + 4), True)
check("...without asking", len(dialogs), 2)
pg.stop_btn.invoke(); pump()
check("Stop Using the Plan turns both off and writes nothing", (PlanSettings.load().active, PlanSettings.load().auto, len(yt.writes)), (False, False, n + 4))
page_mod._now = lambda: NOW
pg.destroy(); pump()

print("\n--- things that go wrong ---")
pg, st, yt = new_page(many)
st.repo.fail_refresh = "invalid_grant"
pg.confirm_btn.invoke()
check("cannot read YouTube first: nothing is sent, and it says to sign in", (wait_for(lambda: not pg._busy), yt.writes, "sign in again" in pg.status_label.cget("text")), (True, [], True))
st.repo.fail_refresh = None
yt.fail = {"V0184": "invalidPublishAt"}   # the first video that goes to a later year
pg.confirm_btn.invoke()
check("YouTube refusing a far date stops there and says which year", (wait_for(lambda: not pg._busy and "refused a date in 2031" in pg.status_label.cget("text")), yt.store["V0188"].publish_at == many[188].publish_at), (True, True))
check("...everything inside the 3 months was still done first", sum(1 for _ in yt.writes) >= 180, True)
pg.destroy(); pump()

print("\n--- the Upload page follows the plan ---")
from ui.widgets.basic_upload_panel import BasicUploadPanel, SelectedVideo
store = fresh_ledger(after)
st = AppState(m_config.AppConfig()); st.client = FakeYouTube(after); st.repo = FakeRepo(st.client)
panel = BasicUploadPanel(root, st)
short, long_ = SelectedVideo("a.mp4", duration_seconds=30), SelectedVideo("b.mp4", duration_seconds=1200)
slot, note = panel._next_slot(st.repo.videos, 2, short)
check("plan off: as before, on to the end of the schedule", note, "")
PlanSettings(active=True).save()
slot, note = panel._next_slot(st.repo.videos, 2, short)
check("plan on: a Short goes to its place and the page says why", (slot.weekday() is not None, note.startswith("3-month plan:")), (True, True))
slot, note = panel._next_slot(st.repo.videos, 2, long_)
check("...a full-length video goes to a Friday in the next 3 months", (slot.weekday(), "next 3 months" in note), (4, True))
check("a full-length upload is coded V0001, not with a Shorts code", (panel._record_queue_position("LONG1", "t", "", True), panel._record_queue_position("SHORT1", "t")), ("V0001", "0190"))
panel.destroy(); pump(0.4)

check("no errors inside the window", root.cb_errors, [])
if errors:
    print("\nFAILURES:", errors); os._exit(1)
print("\nALL CHECKS PASSED"); os._exit(0)
